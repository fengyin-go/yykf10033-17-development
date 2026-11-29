"""签约材料交付包验收测试。

覆盖题述完整业务链路：
1. 同一签约批次勾选两份合同，交付清单登记并打包（ZIP）下载；
2. 下载前第二份合同收款附件更换 -> 待重新核准，第一份仍可先拨款；
3. 重新核准后旧材料包失效，必须登记新签字号材料包才能拨款；
4. 刷新/重复下载、下载失败重试都不新增放款指令、不改变拨款资格；
5. 付款请求必须用实际合同号 + 当前核准附件版次；
6. 已办理成功的放款永远能查到办理时固化的附件编号与签字号；
7. HTTP 路由层行为（含 409 下载失败、回执查询）。

可直接 `python tests/test_signing_package.py` 运行，也可被 pytest 收集。
"""
from __future__ import annotations

import importlib
import io
import os
import sys
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _fresh_store():
    """重新装载 seed/store，返回全新内存仓库与签约服务。"""
    import app.seed as seed_mod
    import app.store as store_mod
    importlib.reload(seed_mod)
    importlib.reload(store_mod)
    import app.services.signing as signing_mod
    importlib.reload(signing_mod)
    from app.store import store
    return store, signing_mod.signing_service


# ---------------------------------------------------------------------------
# 服务层验收
# ---------------------------------------------------------------------------
def test_seed_has_signed_package_and_two_pending_contracts():
    store, svc = _fresh_store()
    packages = svc.list_packages()
    assert any(p["材料包编号"] == "PKG-BATCH-20261120-01" for p in packages)
    seed_pkg = next(p for p in packages if p["材料包编号"] == "PKG-BATCH-20261120-01")
    # 交付清单已登记，含两份合同的核准附件版次
    contracts = {item["合同编号"] for item in seed_pkg["交付清单"]}
    assert contracts == {"CONT-2001", "CONT-2002"}
    assert all(item["版次"] == "V1" for item in seed_pkg["交付清单"])
    # 两笔放款待办初始均可拨款
    todos = {row["关联合同"]: row for row in svc.disburse_todos()}
    assert todos["CONT-2001"]["实时拨款资格"] == "可拨款"
    assert todos["CONT-2002"]["实时拨款资格"] == "可拨款"


def test_package_download_is_zip_and_does_not_create_disburse():
    store, svc = _fresh_store()
    before = len(store.rows("disburse"))
    buffer, message, package = svc.download_package(1)
    assert buffer is not None
    zf = zipfile.ZipFile(buffer)
    names = zf.namelist()
    assert "交付清单.csv" in names
    assert "材料包说明.json" in names
    assert any(name.startswith("CONT-2001/") for name in names)
    assert any(name.startswith("CONT-2002/") for name in names)
    assert package["下载次数"] == 1
    # 下载不产生任何放款指令
    assert len(store.rows("disburse")) == before


def test_repeated_download_and_refresh_never_creates_disburse():
    store, svc = _fresh_store()
    before = len(store.rows("disburse"))
    for _ in range(3):
        svc.download_package(1)
    package = svc.get_package(1)
    assert package["下载次数"] == 3
    assert len(store.rows("disburse")) == before


def test_download_failure_retry_keeps_eligibility():
    store, svc = _fresh_store()
    buffer, message, package = svc.download_package(1, simulate_failure=True)
    assert buffer is None
    assert "失败" in message
    assert package["失败次数"] == 1
    assert package["下载次数"] == 0
    # 失败后资格不变
    todos = {row["关联合同"]: row for row in svc.disburse_todos()}
    assert todos["CONT-2001"]["实时拨款资格"] == "可拨款"
    assert todos["CONT-2002"]["实时拨款资格"] == "可拨款"
    # 重试成功
    buffer, _, package = svc.download_package(1)
    assert buffer is not None and package["下载次数"] == 1
    todos = {row["关联合同"]: row for row in svc.disburse_todos()}
    assert todos["CONT-2002"]["实时拨款资格"] == "可拨款"


def test_replace_attachment_blocks_second_but_first_can_fund():
    store, svc = _fresh_store()
    entry, message = svc.replace_attachment(
        "CONT-2002", "收款账户说明", "收款账户说明_CONT-2002_V2.pdf"
    )
    assert entry is not None and entry["版次"] == "V2" and entry["status"] == "待核准"
    # 旧 V1 仍是已核准状态（未被覆盖删除）
    old = next(
        a for a in svc.list_attachments("CONT-2002")
        if a["版次"] == "V1" and a["附件类型"] == "收款账户说明"
    )
    assert old["status"] == "已核准" and old["是否最新"] is False

    todos = {row["关联合同"]: row for row in svc.disburse_todos()}
    assert todos["CONT-2001"]["实时拨款资格"] == "可拨款"
    assert "待重新核准" in todos["CONT-2002"]["实时拨款资格"]

    # 第一份凭本批签约依据先进入拨款
    view, message = svc.payment_request(9, "CONT-2001", "V1")
    assert view is not None and view["status"] == "已放款"
    assert view["付款回执号"].startswith("RECP-")
    # 第二份在重新核准前任何付款请求都被拒绝
    view, message = svc.payment_request(10, "CONT-2002", "V1")
    assert view is None and "重新核准" in message


def test_approved_new_version_requires_new_sign_package():
    store, svc = _fresh_store()
    entry, _ = svc.replace_attachment(
        "CONT-2002", "收款账户说明", "收款账户说明_CONT-2002_V2.pdf"
    )
    approved, message = svc.approve_attachment(entry["id"])
    assert approved is not None and approved["status"] == "已核准"
    # 旧版次失效
    old = next(
        a for a in svc.list_attachments("CONT-2002")
        if a["版次"] == "V1" and a["附件类型"] == "收款账户说明"
    )
    assert old["status"] == "已失效"

    todo = next(row for row in svc.disburse_todos() if row["关联合同"] == "CONT-2002")
    # 材料包登记版次仍是 V1、签字号仍是旧号 -> 不可拨款
    assert todo["材料包登记版次"] == "V1"
    assert todo["签字号"] == "SIGN-20261120-001"
    assert "版次已过期" in todo["实时拨款资格"]

    # 旧材料包 + 新版次不能拨款
    view, message = svc.payment_request(10, "CONT-2002", "V2")
    assert view is None and "旧材料包不能替代" in message
    # 旧版次同样被拒
    view, _ = svc.payment_request(10, "CONT-2002", "V1")
    assert view is None

    # 重新登记批次 -> 新签字号材料包，清单固化为 V2
    new_pkg, message = svc.register_batch(["CONT-2002"])
    assert new_pkg is not None
    assert new_pkg["签字号"] != "SIGN-20261120-001"
    new_receipt_item = next(
        item for item in new_pkg["交付清单"] if item["附件类型"] == "收款账户说明"
    )
    assert new_receipt_item["版次"] == "V2"
    assert new_receipt_item["附件编号"] == "ATT-CONT-2002-R-02"
    todo = next(row for row in svc.disburse_todos() if row["关联合同"] == "CONT-2002")
    assert todo["实时拨款资格"] == "可拨款"
    assert todo["签字号"] == new_pkg["签字号"]

    view, message = svc.payment_request(10, "CONT-2002", "V2")
    assert view is not None and view["status"] == "已放款"
    assert view["附件版次"] == "V2"
    assert view["回执签字号"] == new_pkg["签字号"]


def test_payment_requires_matching_contract_number():
    store, svc = _fresh_store()
    # 用别的合同号发起 -> 拒绝
    view, message = svc.payment_request(9, "CONT-2002", "V1")
    assert view is None and "合同号" in message
    # 版次与核准不一致 -> 拒绝
    view, message = svc.payment_request(9, "CONT-2001", "V9")
    assert view is None and "核准版次" in message


def test_historical_receipt_keeps_processing_time_credentials():
    store, svc = _fresh_store()
    receipt, message = svc.payment_receipt(4)
    assert receipt is not None
    assert receipt["采用附件编号"] == "ATT-CONT-0004-R-01"
    assert receipt["采用附件版次"] == "V1"
    assert receipt["签字号"] == "SIGN-20261020-004"

    # 事后更换并核准新附件，历史回执仍是办理时的附件编号
    entry, _ = svc.replace_attachment("CONT-0004", "收款账户说明", "新收款说明.pdf")
    svc.approve_attachment(entry["id"])
    receipt2, _ = svc.payment_receipt(4)
    assert receipt2["采用附件编号"] == "ATT-CONT-0004-R-01"
    assert receipt2["采用附件版次"] == "V1"
    assert receipt2["签字号"] == "SIGN-20261020-004"


def test_duplicate_payment_blocked_and_receipt_for_pending_disallowed():
    store, svc = _fresh_store()
    svc.payment_request(9, "CONT-2001", "V1")
    view, message = svc.payment_request(9, "CONT-2001", "V1")
    assert view is None and "重复" in message
    # 未办理成功的放款没有回执
    receipt, message = svc.payment_receipt(10)
    assert receipt is None and "尚未办理成功" in message


def test_register_batch_validation():
    store, svc = _fresh_store()
    package, message = svc.register_batch([])
    assert package is None and "至少勾选" in message
    package, message = svc.register_batch(["CONT-2001", "CONT-2001"])
    assert package is None and "重复" in message
    package, message = svc.register_batch(["NOT-EXIST"])
    assert package is None and "不存在" in message


def test_approve_twice_and_replace_twice_guarded():
    store, svc = _fresh_store()
    entry, _ = svc.replace_attachment("CONT-2002", "收款账户说明", "v2.pdf")
    # 待核准期间不能再换
    again, message = svc.replace_attachment("CONT-2002", "收款账户说明", "v3.pdf")
    assert again is None and "待核准" in message
    svc.approve_attachment(entry["id"])
    # 已核准不能重复核准
    approved, message = svc.approve_attachment(entry["id"])
    assert approved is None and "已核准" in message
    # 核准后可以再换 V3
    v3, message = svc.replace_attachment("CONT-2002", "收款账户说明", "v3.pdf")
    assert v3 is not None and v3["版次"] == "V3"


# ---------------------------------------------------------------------------
# HTTP 路由层验收
# ----------------------------------------------------------------
def _client():
    store, svc = _fresh_store()
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app), store, svc


def test_http_attachment_replace_approve_flow():
    client, store, svc = _client()
    resp = client.post("/api/signing/attachments/replace", json={
        "contract_no": "CONT-2002",
        "attach_type": "收款账户说明",
        "attachment_name": "收款账户说明_CONT-2002_V2.pdf",
    })
    assert resp.status_code == 200 and resp.json()["ok"] is True
    attachment_id = resp.json()["entry"]["id"]

    resp = client.post(f"/api/signing/attachments/{attachment_id}/approve", json={})
    assert resp.status_code == 200 and resp.json()["entry"]["status"] == "已核准"

    resp = client.get("/api/signing/disburse-todos")
    todo = next(item for item in resp.json()["items"] if item["关联合同"] == "CONT-2002")
    assert "版次已过期" in todo["实时拨款资格"]


def test_http_download_success_and_failure():
    client, store, svc = _client()
    before = len(store.rows("disburse"))
    resp = client.get("/api/signing/packages/1/download")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    assert resp.headers["x-sign-no"] == "SIGN-20261120-001"
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    assert "交付清单.csv" in zf.namelist()
    # 失败模拟返回 409，不改变放款数据
    resp_fail = client.get("/api/signing/packages/1/download?fail=true")
    assert resp_fail.status_code == 409
    assert len(store.rows("disburse")) == before


def test_http_payment_request_and_receipt():
    client, store, svc = _client()
    resp = client.post("/api/signing/disburse/9/payment-request", json={
        "contract_no": "CONT-2001",
        "attachment_version": "V1",
    })
    assert resp.status_code == 200 and resp.json()["ok"] is True

    resp = client.get("/api/signing/disburse/9/receipt")
    body = resp.json()
    assert body["receipt"]["采用附件编号"] == "ATT-CONT-2001-R-01"
    assert body["receipt"]["采用附件版次"] == "V1"
    assert body["receipt"]["签字号"] == "SIGN-20261120-001"


def test_http_register_batch_and_list_endpoints():
    client, store, svc = _client()
    resp = client.get("/api/signing/attachments?contract_no=CONT-2001")
    assert resp.status_code == 200 and resp.json()["total"] == 2

    resp = client.post("/api/signing/batches", json={"contract_nos": ["CONT-2001"]})
    assert resp.status_code == 200 and resp.json()["ok"] is True
    package_no = resp.json()["entry"]["材料包编号"]

    resp = client.get("/api/signing/packages")
    assert any(p["材料包编号"] == package_no for p in resp.json()["items"])


def _run_tests():
    funcs = [obj for name, obj in sorted(globals().items()) if name.startswith("test_")]
    passed = failed = 0
    for fn in funcs:
        try:
            fn()
            passed += 1
            print(f"  PASS: {fn.__name__}")
        except AssertionError as exc:
            failed += 1
            print(f"  FAIL: {fn.__name__}: {exc}")
        except Exception as exc:  # pragma: no cover - 防御性输出
            failed += 1
            print(f" ERROR: {fn.__name__}: {type(exc).__name__}: {exc}")
    print(f"\n签约材料交付包测试结果: {passed} 通过, {failed} 失败")
    return failed


if __name__ == "__main__":
    sys.exit(1 if _run_tests() else 0)
