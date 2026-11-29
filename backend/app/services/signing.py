"""签约材料交付包领域服务。

承载“合同签订 → 签约批次材料包 → 放款管理核验拨款”链路上的全部业务规则：

- 合同附件按版次登记，更换附件只产生新的“待核准”版本，旧核准版本在重新核准前
  仍然是放款唯一可用版本；重新核准后旧版失效并同步放款待办的拨款资格。
- 签约批次把勾选的合同打成一个材料交付包，交付清单（含附件编号/版次/签字号）
  在登记时固化，旧材料包不能替代更换后的核准。
- 下载/刷新/重试只改变材料包自身的下载计数，绝不自动新增任何放款指令，
  下载失败也不改变拨款资格。
- 提款经办用实际合同号和附件版次发起付款请求；请求时把采用的材料凭据固化到
  放款单上，已办理成功的放款永远能查到办理时的附件编号与签字号。
"""
from __future__ import annotations

import datetime as _dt
import io
import json
import zipfile
from typing import Any

import app.store as _store_mod

ATTACHMENT_TABLE = "contract_attachment"
BATCH_TABLE = "sign_batch"
PACKAGE_TABLE = "sign_package"
DISBURSE_TABLE = "disburse"
CONTRACT_TABLE = "contract"


def _store():
    return _store_mod.store


def _now() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today() -> str:
    return _dt.date.today().isoformat()


def _next_id(table: str) -> int:
    rows = _store().rows(table)
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _next_seq(prefix: str) -> int:
    rows = _store().rows(PACKAGE_TABLE)
    seq = 0
    for row in rows:
        sign_no = str(row.get("签字号", ""))
        if sign_no.startswith(prefix):
            tail = sign_no.rsplit("-", 1)[-1]
            if tail.isdigit():
                seq = max(seq, int(tail))
    return seq + 1


class SigningService:
    """签约批次、材料包与放款核验的领域服务（不走通用资源路由）。"""

    # ------------------------------------------------------------------
    # 合同附件：查询 / 更换 / 核准
    # ------------------------------------------------------------------
    def list_attachments(self, contract_no: str | None = None) -> list[dict[str, Any]]:
        rows = _store().rows(ATTACHMENT_TABLE)
        if contract_no:
            rows = [row for row in rows if row.get("合同编号") == contract_no]
        return rows

    def latest_approved_attachment(self, contract_no: str, attach_type: str) -> dict[str, Any] | None:
        """返回某合同某类型当前已经核准的最新附件；没有核准则返回 None。"""
        candidates = [
            row for row in _store().rows(ATTACHMENT_TABLE)
            if row.get("合同编号") == contract_no
            and row.get("附件类型") == attach_type
            and row.get("status") == "已核准"
            and row.get("是否最新")
        ]
        return candidates[-1] if candidates else None

    def replace_attachment(
        self,
        contract_no: str,
        attach_type: str,
        attachment_name: str,
        operator: str = "客户经理",
        remark: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """更换附件：登记一版“待核准”新材料，不覆盖、不删除任何旧版。

        旧核准版本在重新核准前保持有效；存在待核准版本期间，依赖该附件的
        放款待办标记为“待重新核准”，旧材料包不得替代更换后的核准。
        """
        contract = self._find_contract(contract_no)
        if contract is None:
            return None, f"合同 {contract_no} 不存在，无法更换附件"
        same_type = [
            row for row in _store().rows(ATTACHMENT_TABLE)
            if row.get("合同编号") == contract_no and row.get("附件类型") == attach_type
        ]
        if not same_type:
            return None, f"合同 {contract_no} 尚未登记{attach_type}，请先登记首版附件"
        pending = [row for row in same_type if row.get("status") == "待核准"]
        if pending:
            return None, f"合同 {contract_no} 的{attach_type}已有待核准版本，请先完成核准"
        last_version = sorted(str(row.get("版次", "V0")) for row in same_type)[-1]
        version_no = int(last_version.lstrip("V")) + 1
        new_version = f"V{version_no}"
        type_code = self._type_code(attach_type)
        attachment_no = f"ATT-{contract_no}-{type_code}-{version_no:02d}"
        entry = {
            "id": _next_id(ATTACHMENT_TABLE),
            "status": "待核准",
            "pending": True,
            "abnormal": False,
            "合同编号": contract_no,
            "合同ID": contract.get("id"),
            "附件类型": attach_type,
            "附件编号": attachment_no,
            "版次": new_version,
            "附件名称": attachment_name or f"{attach_type}_{contract_no}_{new_version}.pdf",
            "核准结果": "待核准",
            "核准人员": "—",
            "核准日期": _today(),
            "是否最新": True,
            "备注说明": remark or f"{operator}登记的更换附件，等待重新核准",
        }
        # 旧版本不再标记为最新，但在新核准前保持“已核准”有效状态。
        for row in same_type:
            row["是否最新"] = False
        _store().rows(ATTACHMENT_TABLE).append(entry)
        self._sync_disburse_eligibility(contract_no)
        return entry, f"附件已更换为{new_version}，待重新核准；旧材料包仍登记原核准版次"

    def approve_attachment(
        self,
        attachment_id: int,
        approver: str = "审批主管",
        remark: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """核准附件版次：新版生效、同类型旧版失效，并同步放款待办。"""
        entry = _store().find(ATTACHMENT_TABLE, attachment_id)
        if entry is None:
            return None, f"附件 {attachment_id} 不存在"
        if entry.get("status") == "已核准":
            return None, f"附件 {entry.get('附件编号')} 已核准，请勿重复核准"
        contract_no = entry["合同编号"]
        attach_type = entry["附件类型"]
        entry["status"] = "已核准"
        entry["pending"] = False
        entry["核准结果"] = "核准通过"
        entry["核准人员"] = approver
        entry["核准日期"] = _today()
        entry["是否最新"] = True
        if remark:
            entry["备注说明"] = remark
        # 同合同同类型的其他版本一律失效（旧材料包不能替代更换后的核准）。
        for row in _store().rows(ATTACHMENT_TABLE):
            if (
                row.get("合同编号") == contract_no
                and row.get("附件类型") == attach_type
                and int(row.get("id", 0)) != attachment_id
            ):
                row["是否最新"] = False
                if row.get("status") == "已核准":
                    row["status"] = "已失效"
                    row["pending"] = False
        self._sync_disburse_eligibility(contract_no)
        return entry, f"附件 {entry['附件编号']}（{entry['版次']}）已核准，旧版次同步失效"

    # ------------------------------------------------------------------
    # 签约批次与材料交付包
    # ------------------------------------------------------------------
    def list_batches(self) -> list[dict[str, Any]]:
        return _store().rows(BATCH_TABLE)

    def list_packages(self) -> list[dict[str, Any]]:
        return _store().rows(PACKAGE_TABLE)

    def register_batch(
        self,
        contract_nos: list[str],
        operator: str = "客户经理",
        remark: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """按勾选合同登记签约批次，并生成材料交付包（交付清单即时固化）。"""
        cleaned = [no.strip() for no in contract_nos if str(no or "").strip()]
        if not cleaned:
            return None, "请至少勾选一份合同再登记签约批次"
        if len(cleaned) != len(set(cleaned)):
            return None, "同一签约批次内合同不能重复勾选"
        manifest: list[dict[str, Any]] = []
        for contract_no in cleaned:
            contract = self._find_contract(contract_no)
            if contract is None:
                return None, f"合同 {contract_no} 不存在，无法加入签约批次"
            if contract.get("status") != "已生效":
                return None, f"合同 {contract_no} 尚未生效，不能登记签约材料"
            approved = [
                row for row in _store().rows(ATTACHMENT_TABLE)
                if row.get("合同编号") == contract_no
                and row.get("status") == "已核准"
                and row.get("是否最新")
            ]
            if not approved:
                return None, f"合同 {contract_no} 缺少已核准附件，不能打包交付"
            for att in approved:
                manifest.append({
                    "合同编号": contract_no,
                    "附件编号": att["附件编号"],
                    "附件类型": att["附件类型"],
                    "版次": att["版次"],
                    "核准结果": att["核准结果"],
                })
        batch_no = f"BATCH-{_today().replace('-', '')}-{_next_id(BATCH_TABLE):02d}"
        batch = {
            "id": _next_id(BATCH_TABLE),
            "status": "已登记",
            "pending": False,
            "abnormal": False,
            "批次编号": batch_no,
            "签约日期": _today(),
            "合同编号列表": ",".join(cleaned),
            "合同数量": len(cleaned),
            "登记人员": operator,
            "备注说明": remark or f"{operator}登记的签约批次",
        }
        _store().rows(BATCH_TABLE).append(batch)
        package = self._build_package(batch_no, cleaned, manifest)
        return package, f"签约批次 {batch_no} 已登记，材料包 {package['材料包编号']} 交付清单已固化"

    def _build_package(
        self,
        batch_no: str,
        contract_nos: list[str],
        manifest: list[dict[str, Any]],
    ) -> dict[str, Any]:
        sign_seq = _next_seq("SIGN")
        sign_no = f"SIGN-{_today().replace('-', '')}-{sign_seq:03d}"
        package = {
            "id": _next_id(PACKAGE_TABLE),
            "status": "已生成",
            "pending": False,
            "abnormal": False,
            "材料包编号": f"PKG-{batch_no}",
            "批次编号": batch_no,
            "签字号": sign_no,
            "合同数量": len(contract_nos),
            "交付清单": manifest,
            "下载次数": 0,
            "失败次数": 0,
            "最近下载": "—",
            "生成时间": _now(),
            "备注说明": "交付清单登记时固化，后续附件更换不回写本材料包",
        }
        _store().rows(PACKAGE_TABLE).append(package)
        # 材料包登记后，把批次合同的放款待办指向本签字号（不新增放款单）。
        for contract_no in contract_nos:
            self._sync_disburse_eligibility(contract_no, package=package)
        return package

    def get_package(self, package_id: int) -> dict[str, Any] | None:
        return _store().find(PACKAGE_TABLE, package_id)

    def find_package_by_no(self, package_no: str) -> dict[str, Any] | None:
        for row in _store().rows(PACKAGE_TABLE):
            if row.get("材料包编号") == package_no:
                return row
        return None

    def download_package(
        self,
        package_id: int,
        *,
        simulate_failure: bool = False,
    ) -> tuple[io.BytesIO | None, str, dict[str, Any] | None]:
        """打包下载材料。

        成功：下载次数 +1、刷新最近下载时间，返回 ZIP 字节流。
        失败：失败次数 +1，不改动交付清单、不触碰任何放款数据与拨款资格。
        无论成功失败都不会新增放款指令。
        """
        package = _store().find(PACKAGE_TABLE, package_id)
        if package is None:
            return None, f"材料包 {package_id} 不存在", None
        if simulate_failure:
            package["失败次数"] = int(package.get("失败次数", 0)) + 1
            return None, "材料包下载失败，可稍后重试；本次失败不改变拨款资格", package
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "交付清单.csv",
                self._manifest_csv(package),
            )
            zf.writestr(
                "材料包说明.json",
                json.dumps(self._package_meta(package), ensure_ascii=False, indent=2),
            )
            for item in package["交付清单"]:
                att = self._find_attachment(item["附件编号"])
                folder = f"{item['合同编号']}/{item['附件类型']}"
                file_name = att.get("附件名称") if att else f"{item['附件编号']}.pdf"
                content = self._attachment_content(att, item)
                zf.writestr(f"{folder}/{file_name}", content)
        buffer.seek(0)
        package["下载次数"] = int(package.get("下载次数", 0)) + 1
        package["最近下载"] = _now()
        return buffer, f"材料包 {package['材料包编号']} 下载成功（签字号 {package['签字号']}）", package

    def _attachment_content(self, att: dict[str, Any] | None, item: dict[str, Any]) -> str:
        """模拟文件正文：真实系统里这里读对象存储，当前只落可核验的文本凭据。"""
        lines = [
            f"材料包文件（模拟）",
            f"合同编号：{item['合同编号']}",
            f"附件编号：{item['附件编号']}",
            f"附件类型：{item['附件类型']}",
            f"版次：{item['版次']}",
            f"核准结果：{item['核准结果']}",
        ]
        if att:
            lines.append(f"附件名称：{att.get('附件名称', '')}")
            lines.append(f"核准人员：{att.get('核准人员', '')}")
            lines.append(f"核准日期：{att.get('核准日期', '')}")
        return "\n".join(lines)

    def _manifest_csv(self, package: dict[str, Any]) -> str:
        header = "合同编号,附件类型,附件编号,版次,核准结果,签字号,材料包编号"
        lines = [header]
        for item in package["交付清单"]:
            lines.append(",".join([
                item["合同编号"],
                item["附件类型"],
                item["附件编号"],
                item["版次"],
                item["核准结果"],
                package["签字号"],
                package["材料包编号"],
            ]))
        return "﻿" + "\n".join(lines) + "\n"

    def _package_meta(self, package: dict[str, Any]) -> dict[str, Any]:
        return {
            "材料包编号": package["材料包编号"],
            "批次编号": package["批次编号"],
            "签字号": package["签字号"],
            "生成时间": package["生成时间"],
            "合同数量": package["合同数量"],
            "下载次数": package["下载次数"],
            "失败次数": package["失败次数"],
            "最近下载": package["最近下载"],
            "交付清单": package["交付清单"],
        }

    # ------------------------------------------------------------------
    # 放款待办：资格同步 / 核验视图 / 付款请求 / 回执
    # ------------------------------------------------------------------
    def disburse_todos(self) -> list[dict[str, Any]]:
        """放款管理待办：每行带当前核准附件、材料包快照与实时拨款资格。"""
        todos = []
        for row in _store().rows(DISBURSE_TABLE):
            todos.append(self._todo_view(row))
        return todos

    def _todo_view(self, row: dict[str, Any]) -> dict[str, Any]:
        contract_no = str(row.get("关联合同", ""))
        latest = self.latest_approved_attachment(contract_no, "收款账户说明")
        view = dict(row)
        view["当前核准附件编号"] = latest.get("附件编号") if latest else "—"
        view["当前核准版次"] = latest.get("版次") if latest else "—"
        view["当前核准结果"] = latest.get("核准结果") if latest else "无核准附件"
        view["材料包登记版次"] = row.get("附件版次", "—")
        view["实时拨款资格"] = self._eligibility(row, latest)
        return view

    def _eligibility(
        self,
        disburse_row: dict[str, Any],
        latest: dict[str, Any] | None,
    ) -> str:
        """拨款资格规则：

        - 已放款：凭据已固化，资格锁定为已拨款。
        - 无已核准附件 / 有待核准更换：不可拨款。
        - 材料包登记版次与当前核准版次不一致：旧材料包失效，待重新核准送新签字号。
        - 版次一致且核准通过：可拨款。
        """
        if disburse_row.get("status") == "已放款":
            return "已拨款（凭据已固化）"
        contract_no = str(disburse_row.get("关联合同", ""))
        pending_replace = any(
            a.get("合同编号") == contract_no
            and a.get("附件类型") == "收款账户说明"
            and a.get("status") == "待核准"
            for a in _store().rows(ATTACHMENT_TABLE)
        )
        if pending_replace:
            return "待重新核准（附件更换中，旧材料包暂停使用）"
        if latest is None:
            return "不可拨款（缺少已核准附件）"
        if latest.get("版次") != disburse_row.get("附件版次"):
            return "不可拨款（材料包版次已过期，需新签字号材料包）"
        if latest.get("核准结果") != "核准通过":
            return f"不可拨款（附件{latest.get('核准结果')}）"
        return "可拨款"

    def _sync_disburse_eligibility(
        self,
        contract_no: str,
        package: dict[str, Any] | None = None,
    ) -> None:
        """把附件核准结果同步到该合同的放款待办（已放款单不动凭据）。

        只有登记新材料包（传入 package）时才改写放款单上的材料包快照
        （附件编号/版次/签字号）；单纯更换或核准附件只重算拨款资格，
        保证旧材料包登记的版次不会被后台偷偷刷新。
        """
        latest = self.latest_approved_attachment(contract_no, "收款账户说明")
        for row in _store().rows(DISBURSE_TABLE):
            if str(row.get("关联合同", "")) != contract_no:
                continue
            if row.get("status") == "已放款":
                # 历史已办理：办理时凭据保持不变，只更新实时资格展示字段。
                row["拨款资格"] = "已拨款（凭据已固化）"
                continue
            if package is not None:
                # 以新材料包固化的清单为准更新快照，而不是直接取最新附件。
                snapshot = next(
                    (
                        item for item in package.get("交付清单", [])
                        if item.get("合同编号") == contract_no
                        and item.get("附件类型") == "收款账户说明"
                    ),
                    None,
                )
                row["材料包编号"] = package["材料包编号"]
                row["签字号"] = package["签字号"]
                if snapshot is not None:
                    row["附件编号"] = snapshot["附件编号"]
                    row["附件版次"] = snapshot["版次"]
            row["拨款资格"] = self._eligibility(row, latest)
            if row["拨款资格"] == "可拨款":
                row["放款状态"] = "待拨款"
            else:
                row["放款状态"] = "签约材料核验中"

    def payment_request(
        self,
        disburse_id: int,
        contract_no: str,
        attachment_version: str,
        operator: str = "提款经办",
    ) -> tuple[dict[str, Any] | None, str]:
        """用实际合同号 + 附件版次发起付款请求。

        校验当前核准版本与材料包快照一致后才允许拨款；拨款成功时把采用的
        附件编号、版次、签字号、回执号固化进放款单，之后附件再更换也不改写。
        """
        row = _store().find(DISBURSE_TABLE, disburse_id)
        if row is None:
            return None, f"放款单 {disburse_id} 不存在"
        if row.get("status") == "已放款":
            return None, f"放款单 {disburse_id} 已办理成功，不能重复发起付款请求"
        if str(row.get("关联合同", "")) != contract_no:
            return None, "合同号与放款单关联合同不一致，拒绝付款"
        pending_replace = any(
            a.get("合同编号") == contract_no
            and a.get("附件类型") == "收款账户说明"
            and a.get("status") == "待核准"
            for a in _store().rows(ATTACHMENT_TABLE)
        )
        if pending_replace:
            return None, "收款附件已更换但尚未重新核准，暂停拨款；新核准附件将随新签字号材料包送达"
        latest = self.latest_approved_attachment(contract_no, "收款账户说明")
        if latest is None:
            return None, "该合同没有已核准的收款附件，不能拨款"
        if latest.get("版次") != attachment_version:
            return None, (
                f"付款请求版次 {attachment_version} 与当前核准版次 {latest.get('版次')} 不一致，"
                "必须使用对应合同已核准的版本"
            )
        if row.get("附件版次") != attachment_version:
            return None, (
                f"材料包登记版次 {row.get('附件版次')} 与核准版次 {attachment_version} 不一致，"
                "旧材料包不能替代更换后的核准，请等待新签字号材料包"
            )
        receipt_no = f"RECP-{_today().replace('-', '')}-{disburse_id:04d}"
        # 固化办理时凭据
        row["status"] = "已放款"
        row["pending"] = False
        row["abnormal"] = False
        row["实际放款"] = _today()
        row["放款状态"] = "已到账"
        row["附件编号"] = latest["附件编号"]
        row["附件版次"] = latest["版次"]
        row["拨款资格"] = "已拨款（凭据已固化）"
        row["付款回执号"] = receipt_no
        row["回执签字号"] = row.get("签字号", "—")
        row["回执材料包"] = row.get("材料包编号", "—")
        row["经办人员"] = operator
        row["备注说明"] = f"{operator}凭{row.get('签字号')}材料包发起付款，凭据已固化"
        return self._todo_view(row), f"付款请求成功，回执号 {receipt_no}，采用 {latest['附件编号']}（{latest['版次']}）"

    def payment_receipt(self, disburse_id: int) -> tuple[dict[str, Any] | None, str]:
        """查核准时采用的证明：已办理成功的放款返回办理时固化的材料凭据。"""
        row = _store().find(DISBURSE_TABLE, disburse_id)
        if row is None:
            return None, f"放款单 {disburse_id} 不存在"
        if row.get("status") != "已放款":
            return None, f"放款单 {disburse_id} 尚未办理成功，暂无付款回执"
        receipt = {
            "放款单ID": row["id"],
            "关联合同": row.get("关联合同"),
            "付款回执号": row.get("付款回执号"),
            "采用附件编号": row.get("附件编号"),
            "采用附件版次": row.get("附件版次"),
            "签字号": row.get("回执签字号", row.get("签字号")),
            "材料包编号": row.get("回执材料包", row.get("材料包编号")),
            "实际放款": row.get("实际放款"),
            "经办人员": row.get("经办人员"),
        }
        return receipt, "回执已返回办理时采用的核准证明"

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------
    def _find_contract(self, contract_no: str) -> dict[str, Any] | None:
        for row in _store().rows(CONTRACT_TABLE):
            if row.get("合同编号") == contract_no:
                return row
        return None

    def _find_attachment(self, attachment_no: str) -> dict[str, Any] | None:
        for row in _store().rows(ATTACHMENT_TABLE):
            if row.get("附件编号") == attachment_no:
                return row
        return None

    @staticmethod
    def _type_code(attach_type: str) -> str:
        """附件类型到附件编号短码的稳定映射。"""
        mapping = {
            "收款账户说明": "R",
            "借款合同正本": "C",
        }
        return mapping.get(attach_type, "D")


signing_service = SigningService()
