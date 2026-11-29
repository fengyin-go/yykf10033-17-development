"""签约材料交付包与放款核验接口。

与通用资源路由并列注册：通用 /api/{module} 路由不承载材料包、ZIP 下载和
付款核验等领域动作，这些接口全部在此分派给 SigningService。
所有下载/重试接口都是只读幂等的，不会产生任何放款指令。
"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.schemas import (
    AttachmentApprovePayload,
    AttachmentReplacePayload,
    BatchRegisterPayload,
    PaymentRequestPayload,
)
from app.services.signing import signing_service

router = APIRouter(prefix="/api/signing", tags=["签约材料交付包"])


@router.get("/attachments")
def list_attachments(contract_no: str | None = Query(default=None)) -> dict:
    items = signing_service.list_attachments(contract_no)
    return {"items": items, "total": len(items)}


@router.post("/attachments/replace")
def replace_attachment(payload: AttachmentReplacePayload) -> dict:
    entry, message = signing_service.replace_attachment(
        payload.contract_no,
        payload.attach_type,
        payload.attachment_name,
        payload.operator,
        payload.remark or "",
    )
    return {"ok": entry is not None, "message": message, "entry": entry}


@router.post("/attachments/{attachment_id}/approve")
def approve_attachment(attachment_id: int, payload: AttachmentApprovePayload) -> dict:
    entry, message = signing_service.approve_attachment(
        attachment_id, payload.approver, payload.remark or ""
    )
    return {"ok": entry is not None, "message": message, "entry": entry}


@router.get("/batches")
def list_batches() -> dict:
    items = signing_service.list_batches()
    return {"items": items, "total": len(items)}


@router.post("/batches")
def register_batch(payload: BatchRegisterPayload) -> dict:
    package, message = signing_service.register_batch(
        payload.contract_nos, payload.operator, payload.remark or ""
    )
    return {"ok": package is not None, "message": message, "entry": package}


@router.get("/packages")
def list_packages() -> dict:
    items = signing_service.list_packages()
    return {"items": items, "total": len(items)}


@router.get("/packages/{package_id}")
def get_package(package_id: int) -> dict:
    package = signing_service.get_package(package_id)
    if package is None:
        raise HTTPException(status_code=404, detail=f"材料包 {package_id} 不存在")
    return package


@router.get("/packages/{package_id}/download")
def download_package(
    package_id: int,
    fail: bool = Query(default=False, description="置 true 模拟下载失败，验证不改变拨款资格"),
) -> StreamingResponse:
    package = signing_service.get_package(package_id)
    if package is None:
        raise HTTPException(status_code=404, detail=f"材料包 {package_id} 不存在")
    buffer, message, package = signing_service.download_package(
        package_id, simulate_failure=fail
    )
    if buffer is None:
        # 失败仍返回 409，不写任何业务数据；前端可直接重试同一材料包。
        raise HTTPException(status_code=409, detail=message)
    file_name = f"{package['材料包编号']}.zip"
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{file_name}\"; filename*=UTF-8''{quote(file_name)}"
            ),
            "X-Sign-No": package["签字号"],
        },
    )


@router.get("/disburse-todos")
def disburse_todos() -> dict:
    """放款待办：附件核准结果、版次与实时拨款资格同步视图。"""
    items = signing_service.disburse_todos()
    return {"items": items, "total": len(items)}


@router.post("/disburse/{disburse_id}/payment-request")
def payment_request(disburse_id: int, payload: PaymentRequestPayload) -> dict:
    entry, message = signing_service.payment_request(
        disburse_id,
        payload.contract_no,
        payload.attachment_version,
        payload.operator,
    )
    return {"ok": entry is not None, "message": message, "entry": entry}


@router.get("/disburse/{disburse_id}/receipt")
def payment_receipt(disburse_id: int) -> dict:
    receipt, message = signing_service.payment_receipt(disburse_id)
    if receipt is None:
        raise HTTPException(status_code=404, detail=message)
    return {"ok": True, "message": message, "receipt": receipt}
