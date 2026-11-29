"""端到端 HTTP 验收脚本：按题述业务叙述逐步操作真实接口。"""
import json
import sys
import urllib.request
import urllib.error
import zipfile
import io

BASE = "http://127.0.0.1:8000"


def call(method: str, path: str, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as resp:
            raw = resp.read()
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, raw
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


def j(method, path, payload=None):
    status, _, raw = call(method, path, payload)
    return status, json.loads(raw.decode())


def step(no, text):
    print(f"\n[{no}] {text}")


checks = []


def expect(cond, msg):
    checks.append(bool(cond))
    print(("  ✓ " if cond else "  ✗ ") + msg)


# 0. 初始：同批两份合同的材料包已登记
step(0, "初始材料包与放款待办")
_, pkgs = j("GET", "/api/signing/packages")
pkg1 = next(p for p in pkgs["items"] if p["材料包编号"] == "PKG-BATCH-20261120-01")
expect(pkg1["签字号"] == "SIGN-20261120-001", f"首包签字号 {pkg1['签字号']}")
_, todos_body = j("GET", "/api/signing/disburse-todos")
todos = {t["关联合同"]: t for t in todos_body["items"]}
expect(todos["CONT-2001"]["实时拨款资格"] == "可拨款", "第一份初始可拨款")
expect(todos["CONT-2002"]["实时拨款资格"] == "可拨款", "第二份初始可拨款")
disburse_count_start = todos_body["total"]

# 1. 下载前更换第二份门店放款合同的收款附件
step(1, "下载前更换第二份合同收款附件")
status, body = j("POST", "/api/signing/attachments/replace", {
    "contract_no": "CONT-2002", "attach_type": "收款账户说明",
    "attachment_name": "收款账户说明_CONT-2002_V2.pdf"})
expect(status == 200 and body["ok"], body["message"])
new_att = body["entry"]
expect(new_att["版次"] == "V2" and new_att["status"] == "待核准", "新附件 V2 待核准")

# 2. 同步放款待办：第一份可先拨款，第二份暂停
step(2, "核准结果同步到放款待办")
_, todos_body = j("GET", "/api/signing/disburse-todos")
todos = {t["关联合同"]: t for t in todos_body["items"]}
expect(todos["CONT-2001"]["实时拨款资格"] == "可拨款", "第一份仍可先拨款")
expect("待重新核准" in todos["CONT-2002"]["实时拨款资格"],
       f"第二份资格：{todos['CONT-2002']['实时拨款资格']}")

# 3. 第一份凭本批签约依据进入拨款
step(3, "第一份合同发起付款请求")
status, body = j("POST", "/api/signing/disburse/9/payment-request", {
    "contract_no": "CONT-2001", "attachment_version": "V1"})
expect(status == 200 and body["ok"], body["message"])
expect(body["entry"]["付款回执号"].startswith("RECP-"), "生成付款回执号")

# 4. 第二份在重新核准前不能拨款（旧材料包不能替代）
step(4, "第二份重新核准前的付款请求被拒")
status, body = j("POST", "/api/signing/disburse/10/payment-request", {
    "contract_no": "CONT-2002", "attachment_version": "V1"})
expect(status == 200 and not body["ok"], f"已拦截：{body['message']}")

# 5. 重新核准 V2
step(5, "核准更换后的收款附件 V2")
status, body = j("POST", f"/api/signing/attachments/{new_att['id']}/approve", {})
expect(status == 200 and body["entry"]["status"] == "已核准", body["message"])
_, todos_body = j("GET", "/api/signing/disburse-todos")
t2 = next(t for t in todos_body["items"] if t["关联合同"] == "CONT-2002")
expect(t2["材料包登记版次"] == "V1" and t2["当前核准版次"] == "V2",
       "材料包仍登记 V1，当前核准已是 V2")
expect("版次已过期" in t2["实时拨款资格"], f"资格：{t2['实时拨款资格']}")

# 6. 旧材料包 + V2 仍拒绝
step(6, "旧签字号材料包不能为 V2 拨款")
status, body = j("POST", "/api/signing/disburse/10/payment-request", {
    "contract_no": "CONT-2002", "attachment_version": "V2"})
expect(not body["ok"] and "旧材料包不能替代" in body["message"], body["message"])

# 7. 下载原材料包（ZIP），验证不产生放款指令
step(7, "下载已签材料包 ZIP")
status, headers, raw = call("GET", "/api/signing/packages/1/download")
expect(status == 200 and headers["content-type"] == "application/zip", "返回 ZIP 流")
expect(headers["x-sign-no"] == "SIGN-20261120-001", "响应头带签字号")
zf = zipfile.ZipFile(io.BytesIO(raw))
expect("交付清单.csv" in zf.namelist(), "ZIP 内含交付清单")
_, todos_body = j("GET", "/api/signing/disburse-todos")
expect(todos_body["total"] == disburse_count_start, "下载未新增任何放款指令")

# 8. 下载失败 + 重试，不改变资格
step(8, "下载失败后重试")
status, _, raw = call("GET", "/api/signing/packages/1/download?fail=true")
expect(status == 409, "失败返回 409")
_, todos_body = j("GET", "/api/signing/disburse-todos")
t2 = next(t for t in todos_body["items"] if t["关联合同"] == "CONT-2002")
expect("版次已过期" in t2["实时拨款资格"], "失败不改变拨款资格")
status, _, _ = call("GET", "/api/signing/packages/1/download")
expect(status == 200, "重试下载成功")

# 9. 重新登记批次 -> 新签字号材料包送达 V2
step(9, "重新核准附件随新签字号材料包送达")
status, body = j("POST", "/api/signing/batches", {"contract_nos": ["CONT-2002"]})
expect(status == 200 and body["ok"], body["message"])
new_pkg = body["entry"]
expect(new_pkg["签字号"] != "SIGN-20261120-001", f"新签字号 {new_pkg['签字号']}")
manifest_r = next(i for i in new_pkg["交付清单"] if i["附件类型"] == "收款账户说明")
expect(manifest_r["版次"] == "V2" and manifest_r["附件编号"] == "ATT-CONT-2002-R-02",
       "新包清单固化为 V2 新附件编号")

# 10. 第二份用实际合同号 + V2 拨款成功
step(10, "第二份合同凭新签字号材料包拨款")
status, body = j("POST", "/api/signing/disburse/10/payment-request", {
    "contract_no": "CONT-2002", "attachment_version": "V2"})
expect(status == 200 and body["ok"], body["message"])
expect(body["entry"]["回执签字号"] == new_pkg["签字号"], "回执关联新签字号")

# 11. 读一笔原先已拨款业务的签约凭据，附件编号仍是办理时版本
step(11, "历史已拨款业务的办理时凭据")
status, body = j("GET", "/api/signing/disburse/4/receipt")
r = body["receipt"]
expect(r["采用附件编号"] == "ATT-CONT-0004-R-01" and r["采用附件版次"] == "V1",
       f"历史回执附件 {r['采用附件编号']}（{r['采用附件版次']}）")
expect(r["签字号"] == "SIGN-20261020-004", f"历史签字号 {r['签字号']}")

# 12. 重复下载 + 重复付款拦截
step(12, "幂等性收尾校验")
for _ in range(2):
    call("GET", "/api/signing/packages/1/download")
_, todos_body = j("GET", "/api/signing/disburse-todos")
expect(todos_body["total"] == disburse_count_start, "重复下载不新增放款指令")
status, body = j("POST", "/api/signing/disburse/9/payment-request", {
    "contract_no": "CONT-2001", "attachment_version": "V1"})
expect(not body["ok"] and "重复" in body["message"], f"重复付款拦截：{body['message']}")

print(f"\n{'='*56}")
print(f"端到端验收：{sum(checks)} 项通过，{len(checks) - sum(checks)} 项失败")
sys.exit(0 if all(checks) else 1)
