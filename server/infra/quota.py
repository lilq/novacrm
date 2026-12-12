"""AI 配额（B-W04，OPS §3.2/§3.3；PRD〔R42〕硬上限）。

口径：
- 统一计费单位 = **折算 token**（tokens × 档位系数，`ai/config/quotas.yaml` 版本化）
- 事实源 = `llm_calls`（逐调用落原始 tokens + rate_version + cost 快照）；
  **实时口径** = Valkey `INCRBY quota:{tenant}:{yyyymm}`（配额判定不作账）
- 对账 = scheduler 每 5 分钟用 llm_calls 聚合校正 Valkey（QuotaExceeded 误判的自愈路径）
- 检查点②（LLM 网关调用前）在本模块 gate()；检查点①（M0 下发前）与③（AUTO_WRITE 执行前）
  复用同一函数（超限 → 拒新，不中断在途调用——允许的透支 = 在途单次 max_tokens）
- 预警 = accrue 后 maybe_warn（warn_ratio/critical_ratio 越线 → 站内信管理员 + 审计；
  每租户每档每月一条；fail-open——预警是成本告知面，不阻断记账与调用）
- 降级语义：Valkey 不可达 → fail-open（配额检查跳过，记账层仍有事实源可事后对账）——
  配额是成本闸不是安全闸，与 RLS 的 fail-closed 性质不同；丢失由对账补齐（OPS §3.2 原案）
"""
from __future__ import annotations

import functools
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .cache import get_valkey
from .log import get_logger

log = get_logger("quota")

_CONFIG = Path(__file__).resolve().parent.parent / "ai" / "config" / "quotas.yaml"


class QuotaExceeded(RuntimeError):
    """租户月度折算 token 硬上限触发（〔R42〕）：拒新任务/调用，不中断在途。"""


@functools.lru_cache(maxsize=1)
def load_quota_config() -> dict:
    return yaml.safe_load(_CONFIG.read_text(encoding="utf-8")) or {}


def rate_for(endpoint: dict) -> float:
    """端点 → 折算系数（tier 近似映射；byok 计额度不记费——cost 由记账层置 0）。"""
    cfg = load_quota_config()
    tier = endpoint.get("tier") or ("local" if endpoint.get("serving") == "local" else "cloud")
    return float(cfg["rates"].get(cfg["tier_rate"].get(tier, "fast"), 1.0))


def _period_key(tenant_id: int) -> str:
    ym = datetime.now(timezone.utc).strftime("%Y%m")
    return f"quota:{tenant_id}:{ym}"


async def period_used(tenant_id: int) -> int:
    """当月已用折算 token（Valkey 实时值；不可达 = 0 + 告警日志——fail-open 语义见模块 docstring）。

    2026-12-12 修复：redis.asyncio 客户端的 get 必须	await——此前同步调用把 coroutine 传给
    int() 抛 TypeError 被 except 吞掉 → 实时读数恒 0（check_budget 只剩预估项在拒新）。
    """
    try:
        return int(await get_valkey().get(_period_key(tenant_id)) or 0)
    except Exception as exc:
        log.awarning("quota read degraded (fail-open)", error=str(exc))
        return 0


def quota_limit(tenant_id: int) -> int:
    """租户月度硬上限（v1 全租户统一初始值；套餐差异由运营按租户覆盖——登记于 quotas.yaml）。"""
    return int(load_quota_config().get("tenant_monthly_quota", 2_000_000))


async def check_budget(tenant_id: int, *, incoming_tokens: int = 0) -> None:
    """预算检查（检查点①②③共用）：已用 + 本次预估 ≥ 上限 → QuotaExceeded（拒新）。

    incoming_tokens：本次调用的预估折算 token（调用方按 max_tokens×系数 预估；粗估即可——
    允许的透支上限 = 在途调用的单次 max_tokens，OPS §3.2 原案）。
    """
    limit = quota_limit(tenant_id)
    if limit <= 0:
        return  # 配额关闭（0/负值 = 不限）——运营显式动作而非缺省
    used = await period_used(tenant_id)
    if used >= limit:
        raise QuotaExceeded(
            f"AI 配额已用尽（本期 {used}/{limit} 折算 token）——数据功能不受影响；请联系管理员调整额度")
    if used + incoming_tokens >= limit:
        raise QuotaExceeded(
            f"AI 配额不足（本期 {used}/{limit}，本次预估 {incoming_tokens}）——请缩小任务或调整额度")


async def accrue(tenant_id: int, cost: float, *, rate_version: str) -> None:
    """记账（网关 _record_llm_call 调用）：Valkey 实时 INCR（折算 token 取整累计）+ 预算预警。"""
    if cost <= 0:
        return
    try:
        used_after = int(await get_valkey().incrby(_period_key(tenant_id), int(round(cost))))
        await get_valkey().expire(_period_key(tenant_id), 40 * 86400)
    except Exception as exc:  # 实时计数失败不影响记账事实源（llm_calls）；对账补齐，预警随之跳过
        log.awarning("quota accrue failed (对账将校正)", error=str(exc))
        return
    await maybe_warn(tenant_id, used_after)


# ── 预算用量预警（warn_ratio/critical_ratio；v3 CostGuard 追踪→预警思想的移植——
#    硬上限熔断由 check_budget 在调用前承担，本层只做「事后用量越线告知」）──────────

_WARN_TTL_S = 40 * 86400  # 与配额计数键同寿命（跨月自然失效）

_QUOTA_ADMIN_SQL = (
    "SELECT DISTINCT m.user_id FROM sys_membership m "
    "JOIN sys_membership_role mr ON mr.membership_id = m.id AND mr.deleted_at IS NULL "
    "JOIN sys_role r ON r.id = mr.role_id AND r.deleted_at IS NULL "
    "WHERE m.tenant_id = :t AND m.deleted_at IS NULL AND m.status NOT IN (2, 3) "
    "AND r.code = 'tenant_admin'"
)


def _warn_flag_key(tenant_id: int, level: str) -> str:
    ym = datetime.now(timezone.utc).strftime("%Y%m")
    return f"quota:warn:{tenant_id}:{ym}:{level}"


def warn_levels() -> list[tuple[str, float]]:
    """预警档位（降序，首个命中档生效；阈值承载于 quotas.yaml——调整属发布事件）。"""
    cfg = load_quota_config()
    return [("critical", float(cfg.get("critical_ratio", 0.95))),
            ("warning", float(cfg.get("warn_ratio", 0.8)))]


async def _notify_quota_admins(tenant_id: int, *, level: str, used: int, limit: int,
                               ratio: float) -> None:
    """站内信通知全部租户管理员 + 哈希链审计留痕（独立系统会话提交，不搭业务事务便车）。"""
    from sqlalchemy import text

    from modules.notification.service import notify

    from .audit_chain import audit_write
    from .db import tenant_session

    pct = f"{ratio:.0%}"
    title = f"AI 配额{'紧急' if level == 'critical' else ''}预警（{pct}）"
    content = (f"本期已用 {used}/{limit} 折算 token（{pct}）。"
               "请评估用量构成（AI 助手 > 用量看板），必要时联系平台调整额度。")
    ref = {"obj_type": "quota", "obj_id": str(tenant_id)}
    async with tenant_session(tenant_id, **{"app.system_job": "1"}) as session:
        admin_ids = [int(x) for x in
                     (await session.execute(text(_QUOTA_ADMIN_SQL), {"t": tenant_id})).scalars().all()]
        for uid in admin_ids:
            await notify(session, tenant_id, uid, "system", title[:255], content=content, ref=ref)
        await audit_write(session, tenant_id, category="QUOTA", action="quota.warn",
                          actor_type=4, actor_name="system", target_type="tenant_quota",
                          target_id=str(tenant_id),
                          after={"level": level, "used": used, "limit": limit,
                                 "ratio": round(ratio, 4), "notified_admins": len(admin_ids)})
        await session.commit()
    # 外推增强面（P2-5）：渠道未配置时 push 返回空表；失败仅告警——不影响站内信已送达的事实
    try:
        from modules.distribution.publisher import push

        await push(title[:255], content)
    except Exception as exc:  # noqa: BLE001 — 外推是增强面，任何故障不得影响记账与站内信
        await log.awarning("quota warn distribution failed", tenant=tenant_id, error=str(exc))


async def maybe_warn(tenant_id: int, used_after: int) -> None:
    """记账后预警检查（accrue 接线）：越线 → 站内信 + 审计；fail-open 不影响记账与业务调用。

    每租户每档每月最多一条（Valkey SETNX 当月锁）——用量在阈值附近波动时不重复打扰；
    对账把计数校正回阈值下方后，当月同档不再重发（避免告警风暴）。
    """
    limit = quota_limit(tenant_id)
    if limit <= 0 or used_after <= 0:
        return
    ratio = used_after / limit
    hit = next(((lv, th) for lv, th in warn_levels() if ratio >= th), None)
    if hit is None:
        return
    level, threshold = hit
    try:
        acquired = await get_valkey().set(_warn_flag_key(tenant_id, level), 1,
                                          nx=True, ex=_WARN_TTL_S)
    except Exception as exc:  # noqa: BLE001 — 锁不可用 = 降级为告警日志（预警是成本告知面，非安全闸）
        await log.awarning("quota warn lock degraded (fail-open)", tenant=tenant_id, error=str(exc))
        return
    if not acquired:
        return  # 本期已发过该档
    try:
        await _notify_quota_admins(tenant_id, level=level, used=used_after,
                                   limit=limit, ratio=ratio)
        await log.awarning("quota warn fired", tenant=tenant_id, level=level,
                           ratio=round(ratio, 4), used=used_after, limit=limit)
    except Exception as exc:  # noqa: BLE001 — 预警通道故障不得影响记账与业务调用
        await log.awarning("quota warn notify failed (不影响记账)", tenant=tenant_id, error=str(exc))


# ── per-Agent 日配额（设计 DoD「按租户/Agent 硬上限」的 Agent 维度；2026-11-28 核查补缺）──

def _agent_period_key(tenant_id: int, agent_id: str) -> str:
    ymd = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"quota:agent:{tenant_id}:{agent_id}:{ymd}"


def agent_quota_limit() -> int:
    """Agent 日上限（折算 token/日/agent；0 = 关闭该维度——运营显式动作）。"""
    return int(load_quota_config().get("agent_daily_quota", 0) or 0)


async def agent_period_used(tenant_id: int, agent_id: str) -> int:
    """Agent 当日已用（Valkey 实时值；不可达 = 0 + 告警——同租户维度 fail-open 口径）。"""
    try:
        return int(await get_valkey().get(_agent_period_key(tenant_id, agent_id)) or 0)
    except Exception as exc:
        log.awarning("agent quota read degraded (fail-open)", error=str(exc))
        return 0


async def check_agent_budget(tenant_id: int, agent_id: str, *, incoming_tokens: int = 0) -> None:
    """Agent 维度预算检查（网关调用前；与租户月度闸串联——任一超限即拒新）。"""
    limit = agent_quota_limit()
    if limit <= 0 or not agent_id:
        return
    used = await agent_period_used(tenant_id, agent_id)
    if used >= limit:
        raise QuotaExceeded(
            f"Agent 日配额已用尽（{agent_id} 本日 {used}/{limit} 折算 token）——明日恢复或联系管理员")
    if used + incoming_tokens >= limit:
        raise QuotaExceeded(
            f"Agent 日配额不足（{agent_id} 本日 {used}/{limit}，本次预估 {incoming_tokens}）——请缩小任务")


async def accrue_agent(tenant_id: int, agent_id: str, cost: float) -> None:
    """Agent 维度记账（与租户维度同调用点；键 24h 过期自清）。"""
    if cost <= 0 or not agent_id:
        return
    try:
        await get_valkey().incrby(_agent_period_key(tenant_id, agent_id), int(round(cost)))
        await get_valkey().expire(_agent_period_key(tenant_id, agent_id), 86400 + 3600)
    except Exception as exc:
        log.awarning("agent quota accrue failed", error=str(exc))


async def reconcile(session, period_month: str | None = None) -> dict:
    """对账（scheduler 每 5 分钟）：llm_calls 聚合当期 → 校正 Valkey 计数。

   偏差口径（验收 ≤2%）：Valkey 是实时口径、llm_calls 是事实源；丢消息/重启场景由本函数收敛。
    session 须已绑定平台可见上下文（llm_calls 按 tenant RLS——本作业按租户分组聚合，需跨租户，
    走 fn 通道或 scheduler 的 system_job GUC；v1 先按「聚合各租户后逐租户 SET」实现）。

    阶段 3.2 修复：聚合只算 `kind='business'`——实时累加（`accrue`）本来就只对 business 生效，
    而对账此前把 eval / judge / ingest / shadow 的成本也加进租户额度，两边口径不一致；
    影子与评测属平台池（`cost_pool='platform'`），不得污染租户配额。
    """
    from sqlalchemy import text

    ym = period_month or datetime.now(timezone.utc).strftime("%Y%m")
    rows = (await session.execute(text(
        "SELECT tenant_id, round(sum(tokens_in + tokens_out) * 1.0) AS raw, "
        "       round(sum(coalesce(cost_num, 0))) AS cost "
        "FROM llm_calls WHERE to_char(gmt_create_time, 'YYYYMM') = :ym "
        "  AND kind = 'business' "
        "GROUP BY tenant_id"), {"ym": ym})).all()
    corrected = 0
    for tid, _raw, cost in rows:
        want = int(cost or 0)
        try:
            key = f"quota:{tid}:{ym}"
            await get_valkey().set(key, want, ex=40 * 86400)
            corrected += 1
        except Exception as exc:
            log.awarning("quota reconcile write failed", tenant=tid, error=str(exc))
    return {"period": ym, "tenants": len(rows), "corrected": corrected}
