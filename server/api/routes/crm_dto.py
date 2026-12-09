"""CRM 列表/详情 DTO 映射（W3.4 拆分）：纯映射，无 IO。

从 `crm_routes.py` 抽出的 `_lead_dto/_opp_dto`；调用点通过别名导入保持兼容。
"""

from __future__ import annotations

from modules.crm.models import CrmLead, CrmOpportunity


def lead_dto(lead: CrmLead) -> dict:
    return {
        "id": lead.id, "lead_unique_code": lead.lead_unique_code, "project_name": lead.project_name,
        "source_type": lead.source_type, "status": lead.status, "intent_amount": lead.intent_amount,
        "owner_user_id": lead.owner_user_id, "contact_name": lead.contact_name,
        "contact_mobile_mask": lead.contact_mobile_mask, "tender_code": lead.tender_code,
        "estimate_bid_date": lead.estimate_bid_date, "last_time": lead.last_time,
        "stale": bool((lead.ext or {}).get("stale")), "project_id": lead.project_id,
        "customer_id": lead.customer_id, "gmt_create_time": lead.gmt_create_time,
    }


def opp_dto(opp: CrmOpportunity) -> dict:
    return {
        "id": opp.id, "project_name": opp.project_name, "customer_id": opp.customer_id,
        "stage_code": opp.stage_code, "win_rate": opp.win_rate, "estimate_amount": opp.estimate_amount,
        "owner_user_id": opp.owner_user_id, "end_type": opp.end_type,
        "close_reason_code": opp.close_reason_code, "end_reason": opp.end_reason,
        "estimate_bid_date": opp.estimate_bid_date, "tender_code": opp.tender_code,
        "bidding_type": opp.bidding_type, "tender_opening_time": opp.tender_opening_time,
        "window_expired": bool((opp.ext or {}).get("window_expired")), "lead_id": opp.lead_id,
        "last_time": opp.last_time, "gmt_create_time": opp.gmt_create_time,
    }


__all__ = ["lead_dto", "opp_dto"]
