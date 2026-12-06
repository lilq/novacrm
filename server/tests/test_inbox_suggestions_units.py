"""V3-P0-3 Inbox 建议办理：归属 fail-closed 与聚合契约单测。"""
import pytest

from api.routes import inbox


def test_owned_tables_cover_business_objects():
    assert set(inbox.OWNED_TABLES) == {"crm_lead", "crm_customer", "crm_opportunity", "crm_task"}


def test_owned_where_covers_every_table():
    for obj_type in inbox.OWNED_TABLES:
        assert f"d.obj_type = '{obj_type}'" in inbox._OWNED_WHERE


@pytest.mark.asyncio
async def test_owned_unknown_type_fail_closed_without_db():
    """未登记类型不查库直接 False——新增对象类型必须显式登记，避免越权读建议。"""
    assert await inbox._owned(None, 1, 1, "crm_bid_request", 1) is False
    assert await inbox._owned(None, 1, 1, "unknown", 1) is False


def test_suggestion_task_body_defaults():
    body = inbox.SuggestionTaskBody()
    assert body.title is None and body.deadline is None
    body2 = inbox.SuggestionTaskBody(title="回电客户", deadline="2026-12-08T10:00:00+08:00")
    assert body2.deadline is not None and body2.deadline.year == 2026
