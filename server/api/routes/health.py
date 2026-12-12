"""健康检查（OPS 运维底线：启动前健康检查）+ I7 RLS 状态面 + 能力就绪探针（§7.5）。

问题背景（P1-04/P1-09/P1-03 配套）：大量「未部署」只能通过 500 或空数据发现（核查 2026-11-27：
OTel 缺包 → 全量 LLM 500、语义层 0 条 → 问数空页面、ASR 未配置 → 任务静默挂起）。
/health/ready 把环境能力如实上报——前端按它展示 DegradedNotice，运维按它判断栈是否完整，
验收按它 gate（不谎报装配位）。

口径：ok=True 仅当「该能力在当前环境真实可用」；不可用附 reason（配置缺失/包缺失）。
探针自身失败不 500（返回 ok=False + reason）——探针是诊断面，不能成为新的业务依赖。
"""

import os

from fastapi import APIRouter, Depends
from sqlalchemy import text as _t
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session, rls_status

router = APIRouter(tags=["health"])


@router.get("/health")
async def health():
    """存活探针始终 200；data.rls 供运维与验收断言读取（不因 RLS 未全开而让探针失败——那会掩盖问题）。

    data.version / data.git_sha：压测指纹探活（PERF_DESIGN §5.1 fingerprint.js〔P4〕）——
    压测前校验「测的是哪一版」，产物记 run manifest；版本由部署注入（NOVA_VERSION /
    NOVA_GIT_SHA），缺省如实报 dev/unknown，不伪造。
    """
    return {"code": "OK", "data": {
        "status": "up",
        "version": os.environ.get("NOVA_VERSION", "dev"),
        "git_sha": os.environ.get("NOVA_GIT_SHA", "unknown"),
        "rls": await rls_status(),
    }}


async def _llm_ready() -> dict:
    """LLM：本地/云端任一配置即可（真连通性由网关调用时降级链兜底——探针不做推理）。"""
    try:
        from infra.config import get_settings

        s = get_settings()
        local = bool(os.environ.get("NOVA_LLM_LOCAL_URL") or getattr(s, "llm_local_url", ""))
        cloud = bool(getattr(s, "llm_api_key", "") or os.environ.get("NOVA_LLM_API_KEY"))
        return {"ok": local or cloud, "local_url": local, "cloud_key": cloud,
                "reason": "" if (local or cloud) else "NOVA_LLM_LOCAL_URL/NOVA_LLM_API_KEY 均未配置"}
    except Exception as exc:
        return {"ok": False, "reason": str(exc)[:200]}


def _asr_ready() -> dict:
    """ASR：NOVA_ASR_URL 配置或 faster-whisper 可导入（与 voice_notes 的转写执行体同判定）。"""
    url = os.environ.get("NOVA_ASR_URL", "")
    if url:
        return {"ok": True, "mode": "runtime"}
    try:
        import faster_whisper  # noqa: F401

        return {"ok": True, "mode": "local"}
    except Exception:
        return {"ok": False, "mode": None,
                "reason": "NOVA_ASR_URL 未配置且 faster-whisper 未安装（任务将挂起 pending_asr，重试上限 5 次）"}


def _docparse_ready() -> dict:
    """文档解析引擎链（P1-03）：paddle 如实上报（env+包双条件）；rapid（pypdf/RapidOCR）保底。"""
    try:
        from modules.docparse.layout import paddle_capability

        paddle = paddle_capability()
    except Exception as exc:
        paddle = {"available": False, "reason": str(exc)[:200]}
    return {"paddle": bool(paddle.get("available")), "paddle_detail": paddle, "rapid": True,
            "reason": "" if paddle.get("available") else
            ("" if not paddle.get("enabled") else "NOVA_DOCPARSE_PADDLE=1 但 paddleocr 未安装——链路降级 rapid/text")}


async def _mcp_ready(session: AsyncSession) -> dict:
    try:
        # ai_mcp_server.status 为 varchar（approved/quarantined/disabled——非 SMALLINT）
        n = (await session.execute(_t("SELECT count(*) FROM ai_mcp_server WHERE status = 'approved'"))).scalar()
        return {"ok": int(n or 0) > 0, "registered": int(n or 0),
                "reason": "" if n else "无已过平台预审（approved）的 MCP server（试点 C-W02 未开始或 demo 未注册）"}
    except Exception as exc:
        return {"ok": False, "registered": 0, "reason": str(exc)[:200]}


async def _semantic_ready(session: AsyncSession) -> dict:
    """语义层三表（P1-08/C-R06）：metrics/dims/terms 计数——0 即「语义层未初始化」，前端显式提示。"""
    try:
        m = (await session.execute(_t("SELECT count(*) FROM semantic_metric WHERE status = 1 AND deleted_at IS NULL"))).scalar()
        d = (await session.execute(_t("SELECT count(*) FROM semantic_dim WHERE status = 1 AND deleted_at IS NULL"))).scalar()
        tr = (await session.execute(_t("SELECT count(*) FROM semantic_term WHERE status = 1 AND deleted_at IS NULL"))).scalar()
        ok = int(m or 0) > 0
        return {"ok": ok, "metrics_count": int(m or 0), "dims_count": int(d or 0), "terms_count": int(tr or 0),
                "reason": "" if ok else "语义层未初始化（make bootstrap / scripts/seed_semantic.py）"}
    except Exception as exc:
        return {"ok": False, "metrics_count": 0, "dims_count": 0, "terms_count": 0, "reason": str(exc)[:200]}


async def _ledger_ready(session: AsyncSession) -> dict:
    """记账链（P0-03 验收面）：llm_calls 最近 1 小时写入量——0 行不代表必然故障（可能无流量），
    与 llm_gateway 失败日志（「llm_calls 记账失败」）联合判读。"""
    try:
        n = (await session.execute(_t(
            "SELECT count(*) FROM llm_calls WHERE gmt_create_time >= now() - interval '1 hour'"))).scalar()
        return {"recent_1h": int(n or 0)}
    except Exception as exc:
        return {"recent_1h": None, "reason": str(exc)[:200]}


def _otel_ready() -> dict:
    try:
        from infra.otel import otel_status

        return otel_status()
    except Exception as exc:  # 探针自身兜底（P1-01 同源：观测永不阻断诊断面）
        return {"available": False, "exporting": False, "reason": str(exc)[:200]}


@router.get("/health/ready")
async def ready(session: AsyncSession = Depends(provide_session)):
    """就绪探针：各能力真实可用态（ok/reason）——环境缺件可发现（替代「500 或空数据」发现方式）。"""
    return {"code": "OK", "data": {
        "llm": await _llm_ready(),
        "asr": _asr_ready(),
        "docparse": _docparse_ready(),
        "mcp": await _mcp_ready(session),
        "semantic": await _semantic_ready(session),
        "ledger": await _ledger_ready(session),
        "otel": _otel_ready(),
        "rls": await rls_status(),
    }}
