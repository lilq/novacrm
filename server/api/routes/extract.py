"""AI 文档抽取路由（C-R05；组装层）。

- POST /ai/extract：file_id + kind（contract/invoice/qualify/performance）→ docparse 解析
  → LLM 抽取（doc.extract SKILL）→ 代码校验（金额/校验位）→ ai_derived 草案 + 返回预填字段；
  置信 <0.8 → review=true（待审，卡片提示）。**不直接建业务对象**——预填经人确认后由
  既有 REST 提交（CW）。
- POST /leads/import/map-suggest：Excel 列头 → 标准字段映射建议（确定性别名表，不调模型〔§5.0〕）。
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai.gateway import KillSwitchActive, check_kill_switch
from ai.ledger import AgentRun
from infra.db import provide_session
from infra.llm_gateway import LlmUnavailable
from infra.snowflake import new_id
from modules.extract.extract import map_columns, run_extract
from modules.kb.models import SysFile
from modules.identity.service import PrincipalContext, is_flag_on
from sqlalchemy import select

from ..deps import actor_of, require_principal

router = APIRouter(prefix="/ai", tags=["extract"])

_KIND_ALIAS = {"contract": "contract", "invoice": "invoice", "qualify": "qualify", "performance": "performance"}
MAX_PARSE_CHARS = 30000


class ExtractBody(BaseModel):
    kind: str = Field(pattern=r"^(contract|invoice|qualify|performance)$")
    file_id: int


@router.post("/extract")
async def extract_doc(body: ExtractBody, session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """文档结构化抽取（C-R05）：预填草案 + 代码校验；低置信待审；人确认提交（CW）。"""
    if not await is_flag_on(principal.tenant_id, "ff_ai_capture"):  # 与录入共用 AI 开关（§5.8 同族能力）
        raise HTTPException(status_code=403, detail={"code": "AI.DISABLED",
                                                     "message": "AI 抽取未开启，请管理员在设置页开启"})
    try:
        async def _flag_checker(tenant_id, key):
            return await is_flag_on(tenant_id, key)

        await check_kill_switch(_flag_checker, tenant_id=principal.tenant_id)
    except KillSwitchActive as exc:
        raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                     "message": "AI 全局止血生效中"}) from exc
    sf = (await session.execute(select(SysFile).where(
        SysFile.id == body.file_id, SysFile.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if sf is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    # docparse 解析（C-R04）：同步 CPU/网络操作放线程池（worker/路由同口径）
    import asyncio

    from modules.docparse import parse_layout

    ext = (sf.file_name or "").rsplit(".", 1)[-1].lower() or "pdf"
    raw = await asyncio.to_thread(_read_file_bytes, sf)
    if raw is None:
        raise HTTPException(status_code=422, detail={"code": "FILE.UNREADABLE", "message": "文件不可读"})
    try:
        doc = await asyncio.to_thread(parse_layout, raw, ext, tenant_id=principal.tenant_id)  # tenant_id 是 keyword-only（layout.parse_layout 签名）
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "FILE.UNPARSEABLE", "message": str(exc)}) from exc
    text = doc.to_markdown()[:MAX_PARSE_CHARS]
    if not text.strip():
        raise HTTPException(status_code=422, detail={"code": "FILE.EMPTY",
                                                     "message": f"解析为空（engine={doc.engine}）——扫描件请确认 VLM/OCR 通道"})
    from ai.skill_registry import try_resolve_skill

    spec = await try_resolve_skill(session, principal.tenant_id, "doc.extract",
                                   agent_id="a4_intel")
    skill_body = spec.body if spec else None
    uid, uname = actor_of(principal)
    import time as _time

    t0 = _time.perf_counter()
    try:
        out = await run_extract(session, principal.tenant_id, body.kind, text, skill_body=skill_body,
                                skill_version=spec.version if spec else "unknown",
                                skill_data_class=spec.max_data_class if spec else None)
    except (LlmUnavailable, ValueError) as exc:
        raise HTTPException(status_code=503 if isinstance(exc, LlmUnavailable) else 422,
                            detail={"code": "LLM.UNAVAILABLE" if isinstance(exc, LlmUnavailable) else "EXTRACT.INVALID",
                                    "message": str(exc)}) from exc
    # 派生层草案（可重算覆盖；kind=extract.{kind}）+ run 记账
    from sqlalchemy import text as _t

    await session.execute(_t(
        "DELETE FROM ai_derived WHERE tenant_id = :t AND obj_type = 'sys_file' AND obj_id = :fid AND kind = :k"),
        {"t": principal.tenant_id, "fid": body.file_id, "k": f"extract.{body.kind}"})
    await session.execute(_t(
        "INSERT INTO ai_derived (id, tenant_id, obj_type, obj_id, kind, value, evidence, confidence, "
        "skill_id, skill_version, agent_id, run_id, model, source_trust, actor_type, creator_id, creator_name, "
        "gmt_create_time) VALUES (:id, :t, 'sys_file', :fid, :k, CAST(:v AS jsonb), CAST(:ev AS jsonb), :cf, "
        "'doc.extract', :sv, 'a4_intel', :rid, :m, 'auto_derived', 2, :c, :cn, now())"),
        {"id": new_id(), "t": principal.tenant_id, "fid": body.file_id, "k": f"extract.{body.kind}",
         "v": json.dumps(out["fields"], ensure_ascii=False, default=str),
         "ev": json.dumps({k: v for k, v in out["fields"].items() if str(k).endswith("_evidence") and v},
                          ensure_ascii=False, default=str),
         "cf": out["confidence"], "rid": new_id(), "m": out["model"], "c": uid, "cn": uname,
         "sv": spec.version if spec else "unknown"})
    latency = int((_time.perf_counter() - t0) * 1000)
    session.add(AgentRun(id=new_id(), tenant_id=principal.tenant_id, agent_id="a4_intel",
                         skill="doc.extract", skill_version=spec.version if spec else "unknown",
                         trigger="web_ui",
                         queue_class="interactive", status=1, turns=1,
                         tokens_in=out["usage"]["tokens_in"], tokens_out=out["usage"]["tokens_out"],
                         model=out["model"], endpoint_id=None, latency_ms=latency, first_token_ms=None,
                         degraded=False, tool_calls=[], creator_id=uid, creator_name=uname))
    await session.commit()
    clean = {k: v for k, v in out["fields"].items() if not str(k).endswith("_evidence")}
    return {"code": "OK", "data": {"kind": body.kind, "fields": clean,
                                   "checks": out["checks"], "confidence": out["confidence"],
                                   "evidence_grounded": out.get("evidence_grounded"),
                                   "review": out["review"], "evidence": {
                                       k[:-len("_evidence")]: v for k, v in out["fields"].items()
                                       if str(k).endswith("_evidence") and v},
                                   "parse_engine": doc.engine, "ai_generated": True,
                                   "note": "AI 预填草案——请核对后提交（提交走对应业务页的创建接口）"}}


class MapSuggestBody(BaseModel):
    headers: list[str] = Field(min_length=1, max_length=60)


@router.post("/leads/import/map-suggest")
async def import_map_suggest(body: MapSuggestBody, principal: PrincipalContext = Depends(require_principal)):
    """线索导入列映射建议（确定性别名表——规则可做的不调模型〔§5.0〕）。"""
    return {"code": "OK", "data": {"ai_generated": False, **map_columns(body.headers)}}


def _read_file_bytes(sf) -> bytes | None:
    """对象存储读取（同步；调用方放线程池——voice_notes 同口径）。"""
    from infra import storage

    try:
        return storage.get_object_raw(sf.storage_key or f"local:{sf.storage_path}")
    except Exception:
        return None
