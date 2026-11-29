"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class AttachmentReplacePayload(BaseModel):
    contract_no: str
    attach_type: str = "收款账户说明"
    attachment_name: str = ""
    operator: str = "客户经理"
    remark: str | None = None


class AttachmentApprovePayload(BaseModel):
    approver: str = "审批主管"
    remark: str | None = None


class BatchRegisterPayload(BaseModel):
    contract_nos: list[str]
    operator: str = "客户经理"
    remark: str | None = None


class PaymentRequestPayload(BaseModel):
    contract_no: str
    attachment_version: str
    operator: str = "提款经办"
