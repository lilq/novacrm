"""CRM 请求模型（W3.4 拆分）：从 crm_routes.py 抽出的 Pydantic body 模型。

仅被 crm_routes 使用；调用点通过导入保持兼容。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class LeadCreate(BaseModel):
    project_name: str = Field(min_length=2, max_length=255)
    source_type: int = 7
    intent_amount: float | None = None
    owner_user_id: int | None = None
    contact_name: str | None = Field(default=None, max_length=128)
    contact_mobile: str | None = Field(default=None, max_length=32)
    tender_code: str | None = Field(default=None, max_length=128)
    estimate_bid_date: str | None = None
    industry: str | None = None
    project_type: str | None = None


class EstablishBody(BaseModel):
    customer_name: str | None = Field(default=None, max_length=255)
    social_credit_code: str | None = Field(default=None, max_length=32)


class FollowBody(BaseModel):
    activity_type: int = Field(ge=1, le=12)
    activity_type_id: int
    content: str | None = None
    next_time: str | None = None
    category: str = "follow"
    lng: float | None = None
    lat: float | None = None
    location_text: str | None = None


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = None
    owner_user_id: int | None = None
    deadline: str | None = None
    related: dict | None = None


class OppUpdate(BaseModel):
    """投标关键信息编辑（阶段准入闸门的补全落点）。"""

    estimate_bid_date: str | None = None
    bidding_type: int | None = Field(default=None, ge=1, le=3)  # 1公开/2邀请/3定向议标
    tender_opening_time: str | None = None
    estimate_amount: float | None = None
    tender_code: str | None = Field(default=None, max_length=128)


class CustomerCreate(BaseModel):
    customer_name: str = Field(min_length=2, max_length=255)
    social_credit_code: str | None = Field(default=None, max_length=32)
    mobile: str | None = Field(default=None, max_length=32)
    telephone: str | None = None
    email: str | None = None
    website: str | None = None
    address: str | None = None
    enterprise_category: int | None = None
    enterprise_nature: int | None = None


class OppCreate(BaseModel):
    project_name: str = Field(min_length=2, max_length=255)
    customer_id: int
    estimate_amount: float | None = None
    estimate_bid_date: str | None = None
    tender_code: str | None = None
    bidding_type: int | None = Field(default=None, ge=1, le=3)
    tender_opening_time: str | None = None


class ContactCreate(BaseModel):
    customer_id: int | None = None  # 路径参数注入；body 不再要求
    name: str = Field(min_length=1, max_length=128)
    mobile: str | None = Field(default=None, max_length=32)
    telephone: str | None = None
    email: str | None = None
    post: str | None = None
    decision_role: int | None = None
    is_primary: bool = False


class OppEnd(BaseModel):
    end_type: int  # 1赢单/2输单/3关闭
    close_reason_code: str | None = None
    end_reason: str | None = None


__all__ = [
    "LeadCreate", "EstablishBody", "FollowBody", "TaskCreate",
    "OppUpdate", "CustomerCreate", "OppCreate", "ContactCreate", "OppEnd",
]
