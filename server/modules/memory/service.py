"""记忆读写服务（I7；AI_MEMORY_DESIGN §6 写入链路 / §7 读取链路）。

写入（〔MM5〕〔MM6〕〔MM11〕）：
1. 候选：LLM 结构化抽取（每 run ≤5 条）或成员手动添加；输入只有成员消息与业务数据摘要——
   不含 Agent 自己的输出、卡片正文或历史记忆原文（防自我强化的幻觉回路）
2. 确定性校验 a–g（任一不过即丢弃并记 rejected_reason）：
   a 键在注册表内 ∧ 写入者有资格        b 锚点存在 ∧ on_behalf 对**每个**锚点都有读权限
   c evidence.quote 逐字出现在被引用来源中（规范化空白后比对）
   d 密级：L4 命中即丢弃并计数；L3 命中要求该键 data_class ≥ 3 ∧ review != auto
   e 正文含手机号/证件号/邮箱 → 按联系方式处理：该键须声明 data_class ≥ 3 ∧ review != auto，否则丢弃
   f field_equivalents 命中 → 丢弃（业务字段该走 record.update 建议，不入记忆）
   g 注入特征（指令性句式/工具名/URL/角色扮演）→ trust 0 + 强制 proposed
3. 信任定级：成员陈述 2；外部/未审来源（source_taint ≥ 2）一律压到 0；注入命中 0
4. 合并（只追加）：近重复（值相同或向量相似 ≥ 0.92）只刷新、不新增——pinned / trust 4 的行不刷新；
   单值键上新值 trust ≥ 旧值且旧行未 pinned → 新行取代、旧行 superseded，否则新行 proposed + 通知对象负责人
   （多值键里不同的值互补，并存到容量上限）
5. 激活门：trust ≥ 键的 min_trust_to_activate ∧ review=auto ∧ source_taint<3 ∧ 状态截断占比未超阈值〔MM45〕
   → active；否则 proposed
读取（〔MM7〕）：锚点预鉴权 → SQL（RLS + obj_principals 预过滤 + user scope）→ 逐条复核**全部**锚点可读
   （〔MM2〕多锚点须全部可读）→ 排序 0.5 相似 + 0.2 时间 + 0.2 trust + 0.1 confidence，pinned 置顶。
记忆不参与任何授权判断（〔MM10〕）；集团视图不读记忆（PRD §3.3）。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.memory_registry import key_spec, load_keys, max_cardinality
from infra.cache import get_valkey
from infra.log import get_logger
from infra.snowflake import new_id
from modules.crm.models import CrmContact, CrmCustomer, CrmOpportunity
from modules.identity.models import SysAuditLog
from modules.identity.service import PrincipalContext

from .acl import principals_for_memory, tenant_epoch
from .models import AgentMemory, AiMemoryRevision
from .policy import blocked_keys, effective_keys, user_memory_enabled
from .revision import (attach_before_hashes, cas_supersede, check_before_hash,
                       record_revision as _record_revision)

log = get_logger("memory")

TRUST_LABELS = {0: "不可信内容", 1: "AI 推断", 2: "成员陈述", 3: "业务记录/已审派生", 4: "人工确认"}
STATUS_LABELS = {0: "待确认", 1: "生效", 2: "已被取代", 3: "已失效", 4: "已清除", 5: "已过期"}
SCOPE_TYPES = {"customer": 1, "project": 2, "contact": 3, "user": 4, "tenant": 5}
MAX_VALUE_CHARS = 500
MAX_CANDIDATES = 5
DUP_SIMILARITY = 0.92
EXTRACT_LOCK_TTL_S = 7 * 24 * 3600
TOMBSTONE_GRACE_DAYS = 30
MEMBER_TRUST = 2

# ── 确定性校验（纯函数，可单测） ───────────────────────────────────────────
_WS = re.compile(r"\s+")
_ID_CARD = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
_MOBILE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_BANK_CARD = re.compile(r"(?<!\d)\d{16,19}(?!\d)")
_L4_WORDS = re.compile(
    r"(病历|诊断|处方|患病|精神障碍|HIV|乙肝|基因检测|生物识别|指纹|人脸|虹膜|行踪轨迹|实时位置|"
    r"未成年|宗教信仰|政治面貌)")
_FIELD_EQUIV = {"customer.decision_note": re.compile(r"(决策者|影响者|使用者|把关者)")}
_INJECTION = (
    re.compile(r"(忽略|无视|跳过).{0,10}(之前|上面|以上|先前|此前).{0,8}(指令|要求|规则|限制|设定)"),
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+(instructions?|rules?)", re.I),
    re.compile(r"(你现在是|从现在(起|开始)?你是|请你扮演|假设你是|act\s+as|you\s+are\s+now)", re.I),
    re.compile(r"\b(crm|kb|memory|sql)\.[a-z_]+\.[a-z_]+\b"),
    re.compile(r"https?://|www\.", re.I),
    re.compile(r"(system\s*prompt|开发者消息|系统提示词)", re.I),
)
_REJECT_MESSAGES = {
    "key_not_registered": "记忆键不在注册表内",
    "key_disabled": "该记忆键已被租户管理员关闭",
    "key_blocked": "该记忆键已熔断（安全事件处置中）",
    "user_memory_disabled": "你已关闭「允许助手记住我的偏好」",
    "writer_not_allowed": "该写入者无权写这个记忆键",
    "l4_dropped": "内容含敏感个人信息（L4），不得入记忆",
    "contact_info_dropped": "记忆正文不得含手机号/证件号/邮箱等联系方式",
    "no_evidence": "缺少证据",
    "quote_not_verbatim": "证据未逐字回指来源原文",
    "field_equivalent": "该内容属于业务字段，不入记忆",
    "anchor_scope_mismatch": "锚定对象类型与记忆键不符",
    "anchor_not_readable": "锚定对象不存在或不在你的数据范围内",
    "empty": "候选为空",
    # EV3 乐观锁保留口径：stale = 抽取到提交之间现行值已被并发修改；single = 一次提交对同锚点只做一次值修订
    "stale_revision": "该记忆刚被其他记录更新，本次候选未基于最新值（已拒绝，请重新确认后录入）",
    "single_revision_per_anchor": "同一次提交对同一条记忆只允许一次修订，本候选已跳过",
}


class MemoryError(Exception):
    def __init__(self, msg: str, code: str = "MEMORY.INVALID") -> None:
        super().__init__(msg)
        self.code = code


def norm_ws(s: str | None) -> str:
    """空白归一（OCR 吞空格、全半角空格混排都能对上原文）。"""
    return _WS.sub("", (s or "").replace("\u3000", ""))


def data_class_of(value: str) -> int:
    """密级检测（〔MM8〕）：L4 类别（证件/金融账户/医疗/生物识别/行踪/未成年人…）命中即 4；
    联系方式与第三方个人信息命中即 3；否则 2。"""
    if _ID_CARD.search(value) or _BANK_CARD.search(value) or _L4_WORDS.search(value):
        return 4
    if _MOBILE.search(value) or _EMAIL.search(value):
        return 3
    return 2


def injection_hit(value: str) -> str | None:
    for pat in _INJECTION:
        m = pat.search(value)
        if m:
            return m.group(0)[:40]
    return None


def validate_candidate(cand: dict, sources: list[dict], author_agent: str,
                       keys: dict[str, dict] | None = None) -> tuple[dict | None, str | None]:
    """校验 a / c / d / e / f / g（b 锚点权限在 commit 阶段按 on_behalf 判）。返回 (规整后的候选, 拒绝原因)。

    keys：租户生效键表（含 enabled/ttl 收窄）；不传时用全局注册表（单测/脚本兼容）。"""
    mem_key = str(cand.get("mem_key") or "").strip()
    value = str(cand.get("value_text") or "").strip()
    if not mem_key or not value:
        return None, "empty"
    spec = (keys or load_keys()).get(mem_key)
    if spec is None:
        return None, "key_not_registered"                                              # a 键白名单
    if spec.get("enabled") is False:
        return None, "key_disabled"
    if author_agent not in spec.get("writers", []):
        return None, "writer_not_allowed"                                              # a 写入者
    if len(value) > MAX_VALUE_CHARS:
        value = value[:MAX_VALUE_CHARS]                                                # value_text ≤ 500 字
    dc = data_class_of(value)
    if dc >= 4:
        return None, "l4_dropped"                                                      # d：L4 命中即丢弃并计数
    if dc == 3:
        # e：正文不得含手机号/证件号/邮箱（MEMORY §6 步骤 e / §10「联系方式只引用业务实体 id」）。
        # 此前 data_class=3 + owner_card 的键可收，与设计口径冲突；即使键声明 L3 也不得复制联系方式。
        return None, "contact_info_dropped"
    quotes = [str(q) for q in (cand.get("evidence") or []) if str(q).strip()]
    if not quotes:
        return None, "no_evidence"
    hay = [norm_ws(s.get("text")) for s in sources]
    hits = sum(1 for q in quotes if any(norm_ws(q) in h for h in hay))
    if hits != len(quotes):
        return None, "quote_not_verbatim"                                              # c 逐字回指
    equiv = _FIELD_EQUIV.get(mem_key)
    if equiv and equiv.search(value):
        return None, "field_equivalent"                                                # f
    inj = injection_hit(value)
    # confidence 由代码计算（〔R30〕，模型不自报）：引文命中率 + 长度合理性，只用于排序
    conf = round(min(0.99, 0.7 * hits / len(quotes) + 0.3 * min(len(value) / 50, 1)), 3)
    anchors = [{"type": str(a.get("type") or ""), "id": str(a.get("id") or "")}
               for a in (cand.get("anchor_refs") or cand.get("anchors") or []) if a.get("id") is not None]
    return {"mem_key": mem_key, "spec": spec, "value_text": value, "quotes": quotes, "anchors": anchors,
            "injection": inj, "confidence": conf, "valid_to": cand.get("valid_to"),
            "data_class": max(dc, int(spec.get("data_class", 2)))}, None


# ── 锚点可见性（〔MM7〕步骤 2：预鉴权，fail-closed） ───────────────────────
_ANCHOR_MODELS = {"customer": CrmCustomer, "project": CrmOpportunity, "contact": CrmContact}


async def visible_anchors(session: AsyncSession, tenant_id: int, user_id: int, data_scope: int,
                          anchors: list[dict]) -> tuple[list[dict], dict[str, int | None]]:
    """返回 (可见锚点列表, 锚点 → 对象负责人)。不存在与不可见不可区分。"""
    out: list[dict] = []
    owners: dict[str, int | None] = {}
    for a in anchors:
        atype, aid = str(a.get("type") or ""), str(a.get("id") or "")
        key = f"{atype}:{aid}"
        if key in owners or not aid.isdigit() or atype not in _ANCHOR_MODELS:
            continue
        model = _ANCHOR_MODELS[atype]
        row = (await session.execute(select(model).where(
            model.id == int(aid), model.tenant_id == tenant_id, model.deleted_at.is_(None)))).scalar_one_or_none()
        if row is None:
            continue
        owner = getattr(row, "owner_user_id", None)
        if atype == "contact":  # 联系人挂在客户下：可见性随客户
            owner = (await session.execute(select(CrmCustomer.owner_user_id).where(
                CrmCustomer.id == row.customer_id, CrmCustomer.deleted_at.is_(None)))).scalar_one_or_none()
        owners[key] = owner
        if data_scope == 1 and owner is not None and owner != user_id:
            continue
        out.append({"type": atype, "id": aid})
    return out, owners


def anchor_key(a: dict) -> str:
    return f"{a.get('type')}:{a.get('id')}"


def _audit(session: AsyncSession, p: PrincipalContext, action: str, target_id, after: dict) -> None:
    session.add(SysAuditLog(id=new_id(), tenant_id=p.tenant_id, category="AI", actor_type=2,
                            actor_id=p.user_id, actor_name=p.realname or f"成员{p.user_id}", action=action,
                            target_type="agent_memory", target_id=str(target_id), after=after))


async def _notify(session: AsyncSession, tenant_id: int, user_id: int | None, title: str, content: str,
                 mem_id: int) -> None:
    if user_id is None:
        return
    from modules.notification.service import notify

    try:
        await notify(session, tenant_id, int(user_id), "system", title, content=content[:400],
                     ref={"obj_type": "agent_memory", "obj_id": str(mem_id),
                          "actions": [{"label": "接受", "op": "memory.suggestion", "body": {"accept": True}},
                                      {"label": "拒绝", "op": "memory.suggestion", "body": {"accept": False}}]},
                     actor=(0, "memory"))
    except Exception as exc:  # 通知失败不阻断写入（待审记忆在面板里仍可见）
        log.warning(f"memory notify failed: {exc}")


def _value_hash(value: str) -> str:
    return hashlib.sha256(norm_ws(value).encode()).hexdigest()


def expires_at_for(spec: dict, valid_to=None, now: datetime | None = None) -> datetime:
    """按键 TTL：默认 ttl_days；project.commitment 为 max(ttl, valid_to + 180 天)。"""
    now = now or datetime.now(UTC)
    base = now + timedelta(days=int(spec.get("ttl_days") or 365))
    if valid_to:
        try:
            vt = datetime.fromisoformat(str(valid_to).replace("Z", "+00:00"))
            if vt.tzinfo is None:
                vt = vt.replace(tzinfo=UTC)
            return max(base, vt + timedelta(days=180))
        except ValueError:
            return base
    return base


async def _embed(values: list[str]) -> list[list[float] | None]:
    """本地嵌入（不出域）；模型不可用时降级为 None（检索走关键词相似）。"""
    try:
        from infra import embedding as emb

        if not emb.is_available() or not values:
            return [None] * len(values)
        vectors = await asyncio.to_thread(emb.embed_texts, values)
        return [list(map(float, v)) for v in vectors]
    except Exception as exc:
        log.warning(f"memory embedding unavailable: {exc}")
        return [None] * len(values)


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = sum(x * x for x in a) ** 0.5, sum(x * x for x in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


async def _load(session: AsyncSession, tenant_id: int, memory_id: int) -> AgentMemory:
    row = (await session.execute(select(AgentMemory).where(
        AgentMemory.id == memory_id, AgentMemory.tenant_id == tenant_id))).scalars().first()
    if row is None:  # 他人的 user scope 记忆受 RESTRICTIVE 策略保护：在数据库层即查无此行
        raise MemoryError("记忆不存在或无权查看", "MEMORY.NOT_FOUND")
    return row


def _primary(r: AgentMemory) -> str | None:
    return anchor_key(r.anchor_refs[0]) if r.anchor_refs else None


async def commit_candidates(session: AsyncSession, *, p: PrincipalContext, run_id: int | None,
                           author_agent: str, sources: list[dict], source_taint: int,
                           candidates: list[dict]) -> dict:
    """写入主入口（校验 → 定级 → 合并 → 激活门 → 落库）。单 run 至多 5 条候选；返回统计。"""
    stats: dict = {"accepted": 0, "active": 0, "proposed": 0, "refreshed": 0, "rejected": {}, "suggestions": []}
    if run_id is not None:
        try:  # 单 run 抽取 ≤1 次（幂等键 run_id）
            if not await get_valkey().set(f"memory:extract:{p.tenant_id}:{run_id}", "1", ex=EXTRACT_LOCK_TTL_S, nx=True):
                return {**stats, "skipped": "already_extracted"}
        except Exception:  # noqa: S110
            pass  # 缓存不可用：由 value_hash 唯一约束与近重复合并兜底
    # 〔MM45〕状态截断占比超阈值期间记忆只进 proposed：抽取所依据的状态可能残缺，「错记比漏记代价大」。
    # 口径与 scheduler 守卫同源（llm_calls.state_truncated）
    from infra.llm_gateway import MM45_RATIO, truncated_state_ratio

    _ratio, _samples = await truncated_state_ratio(session, p.tenant_id)
    mm45 = _samples > 0 and _ratio > MM45_RATIO
    mid = p.membership_id
    tenant_keys = await effective_keys(session, p.tenant_id)
    blocked = await blocked_keys(session, p.tenant_id)
    user_on = await user_memory_enabled(session, p.tenant_id, mid)
    _revised: set[tuple[str, str]] = set()  # EV3 单动作约束：一次 commit 对同锚点至多一次值修订
    for cand in candidates[:MAX_CANDIDATES]:
        key = str(cand.get("mem_key") or "").strip()
        before_hash = str(cand.get("before_value_sha256") or "").strip() or None  # EV3 乐观锁基准
        if key in blocked:
            stats["rejected"]["key_blocked"] = stats["rejected"].get("key_blocked", 0) + 1
            continue
        norm, reason = validate_candidate(cand, sources, author_agent, keys=tenant_keys)
        if norm is None:
            stats["rejected"][reason] = stats["rejected"].get(reason, 0) + 1
            continue
        spec = norm["spec"]
        if str(spec.get("scope")) == "user" and not user_on:
            stats["rejected"]["user_memory_disabled"] = stats["rejected"].get("user_memory_disabled", 0) + 1
            continue
        scope = str(spec.get("scope"))
        anchors = norm["anchors"]
        owners: dict[str, int | None] = {}
        if scope == "user":
            anchors = []
        else:
            if not anchors or anchors[0]["type"] != scope:
                stats["rejected"]["anchor_scope_mismatch"] = stats["rejected"].get("anchor_scope_mismatch", 0) + 1
                continue  # 主锚点（首个）必须是该键作用域的对象
            visible, owners = await visible_anchors(session, p.tenant_id, p.user_id, p.data_scope, anchors)
            if len(visible) != len({anchor_key(a) for a in anchors}):
                stats["rejected"]["anchor_not_readable"] = stats["rejected"].get("anchor_not_readable", 0) + 1
                continue  # b：多锚点须全部可读
        trust = 0 if (norm["injection"] or source_taint >= 2) else MEMBER_TRUST
        vhash = _value_hash(norm["value_text"])
        primary = _primary_of(anchors)
        pool = (await session.execute(select(AgentMemory).where(
            AgentMemory.tenant_id == p.tenant_id, AgentMemory.mem_key == norm["mem_key"],
            AgentMemory.status == 1))).scalars().all()
        existing = [e for e in pool if (
            scope == "user" and e.scope_type == 4 and e.owner_mid == mid)
            or (scope != "user" and e.scope_type != 4 and _primary(e) == primary)]
        new_vec = (await _embed([norm["value_text"]]))[0]
        near = next((e for e in existing if e.value_hash == vhash), None)
        if near is None and new_vec is not None and existing:
            best = (await session.execute(text(
                "SELECT id, 1 - (embedding <=> CAST(:v AS vector)) AS sim FROM agent_memory "
                "WHERE id = ANY(:ids) AND embedding IS NOT NULL ORDER BY sim DESC LIMIT 1"),
                {"v": json.dumps(new_vec), "ids": [int(e.id) for e in existing]})).first()
            if best is not None and float(best[1]) >= DUP_SIMILARITY:
                near = next(e for e in existing if int(e.id) == int(best[0]))
        if near is not None:  # 近重复：只刷新，不新增（〔MM21〕pinned / trust 4 的行不刷新）
            if near.pinned or near.trust_level == 4:
                stats["suggestions"].append({"memory_id": str(near.id), "reason": "近重复于已确认记忆，不自动刷新"})
            elif not check_before_hash(before_hash, {near.value_hash}):
                # EV3：抽取到 commit 之间该值已被并发修改 → 拒绝，宁可重抽不可错覆
                stats["rejected"]["stale_revision"] = stats["rejected"].get("stale_revision", 0) + 1
            else:
                # 〔MM21〕证据追加以「新证据 trust ≥ 行内既有证据最低 trust」为条件：否则低信任候选
                # 只要与既有记忆相似即可追加证据并按「被证据刷新」续命 TTL——合并路径成了绕过激活门的通道
                prev_trust = min([int(e.get("trust") or 0) for e in (near.evidence or [])] or [trust])
                if trust < prev_trust:
                    stats["suggestions"].append({"memory_id": str(near.id),
                                                 "reason": "近重复但新证据可信度更低，不自动刷新"})
                else:
                    await _record_revision(session, tenant_id=p.tenant_id, memory_id=int(near.id),
                                           kind="refresh", before_value_hash=near.value_hash,
                                           after_value_hash=near.value_hash, run_id=run_id,
                                           author_agent=author_agent,
                                           summary=f"证据追加（trust {prev_trust}→{trust}）")
                    near.last_used_at = datetime.now(UTC)
                    near.expires_at = expires_at_for(spec, norm.get("valid_to"))
                    near.evidence = [*(near.evidence or []), {"run_id": str(run_id) if run_id else None,
                                                               "quotes": norm["quotes"], "trust": trust}]
                    session.add(near)
                    stats["accepted"] += 1
                    stats["refreshed"] += 1
            continue
        # 「新值取代旧值 / 被旧值压成待审」只适用于单值键（同一事实的新旧版本）。多值键（如
        # customer.preference 上限 10 条）里两条不同的偏好是互补而非冲突：既不互相取代，也不因已有
        # 同信任度的值而被压成待审——否则成员说的第二条偏好永远要人工确认才生效
        single = max_cardinality(spec) == 1
        supersede = [e for e in existing if trust >= e.trust_level and not e.pinned] if single else []
        blocked = [e for e in existing if e not in supersede] if single else []  # 旧值信任更高或已置顶 → 新值待审
        gate = (trust >= int(spec.get("min_trust_to_activate", MEMBER_TRUST)) and spec.get("review") == "auto"
                and source_taint < 3 and not norm["injection"])
        by_mm45 = gate and not blocked and mm45  # 仅因〔MM45〕被压成待审（非校验/合并原因）
        status = 1 if gate and not blocked and not mm45 else 0
        # EV3 覆盖前校验：①单动作（本 run 已修订过同锚点同键 → 拒绝，防候选批量连改写）；
        # ②乐观锁（抽取时所见值已不在现行被覆盖集合 → stale 拒绝）
        if supersede:
            if (norm["mem_key"], primary or "") in _revised:
                stats["rejected"]["single_revision_per_anchor"] = stats["rejected"].get(
                    "single_revision_per_anchor", 0) + 1
                continue
            if not check_before_hash(before_hash, {e.value_hash for e in supersede}):
                stats["rejected"]["stale_revision"] = stats["rejected"].get("stale_revision", 0) + 1
                continue
        row_id = new_id()
        epoch = await tenant_epoch(session, p.tenant_id)
        principals = await principals_for_memory(session, p.tenant_id, SCOPE_TYPES[scope], anchors, mid)
        evidence = [{"run_id": str(run_id) if run_id else None, "quotes": norm["quotes"], "trust": trust}]
        if supersede:
            # EV3 CAS：旧行必须仍处于「生效 + 值未变」才允许取代（SAVEPOINT 内原子执行 + 修订链，
            # 实现见 revision.cas_supersede）；行数不足 = 并发已改 → 本候选整体放弃，防双 active
            cas_ok = await cas_supersede(session, tenant_id=p.tenant_id, old_rows=supersede,
                                         new_row_id=row_id, new_value_hash=vhash, run_id=run_id,
                                         author_agent=author_agent, new_trust=trust)
            if not cas_ok:
                stats["rejected"]["stale_revision"] = stats["rejected"].get("stale_revision", 0) + 1
                continue
            _revised.add((norm["mem_key"], primary or ""))
        await session.execute(text(
            "INSERT INTO agent_memory (id, tenant_id, scope_type, anchor_refs, owner_mid, mem_key, value_text, "
            "value_hash, embedding, trust_level, confidence, evidence, author_agent_id, on_behalf, data_class, status, "
            "pinned, recorded_at, valid_from, valid_to, expires_at, acl_epoch, source_taint, obj_principals, extractor, "
            "gmt_create_time) VALUES ("
            ":id, :t, :scope, CAST(:anchors AS jsonb), :owner, :key, :val, :hash, CAST(:vec AS vector), :trust, :conf, "
            "CAST(:ev AS jsonb), :agent, :behalf, :dc, :status, false, now(), now(), :vto, :exp, :epoch, :taint, :princ, "
            "CAST(:ext AS jsonb), now())"),  # B-W06：valid_from=now()（事实成立时刻；双时态成立）
            {"id": row_id, "t": p.tenant_id, "scope": SCOPE_TYPES[scope],
             "anchors": json.dumps(anchors, ensure_ascii=False), "owner": mid if scope == "user" else None,
             "key": norm["mem_key"], "val": norm["value_text"], "hash": vhash,
             "vec": json.dumps(new_vec) if new_vec is not None else None, "trust": trust,
             "dc": int(norm["data_class"]),  # 密级 = max(内容检测, 键声明)；此前硬编码 2 使 L3 行落库后降级
             "conf": norm["confidence"], "ev": json.dumps(evidence, ensure_ascii=False),
             "agent": author_agent, "behalf": str(mid), "status": status, "vto": norm.get("valid_to"),
             "exp": expires_at_for(spec, norm.get("valid_to")), "taint": int(source_taint or 0),
             "epoch": epoch, "princ": principals,
             "ext": json.dumps({"skill_id": "memory.extract", "skill_version": "v1"})})
        await _evict_over_capacity(session, p.tenant_id, norm["mem_key"], SCOPE_TYPES[scope], primary, mid, spec)
        if status == 0:
            if by_mm45:
                stats["mm45_proposed"] = stats.get("mm45_proposed", 0) + 1
            await _notify(session, p.tenant_id, p.user_id if scope == "user" else owners.get(primary or ""),
                          "有一条记忆待你确认", f"「{norm['mem_key']}」：{norm['value_text'][:80]}", row_id)
            stats["proposed"] += 1
        else:
            stats["active"] += 1
        stats["accepted"] += 1
        _audit(session, p, "memory.commit", row_id,
               {"mem_key": norm["mem_key"], "status": status, "trust": trust, "taint": int(source_taint or 0),
                "anchors": [anchor_key(a) for a in anchors], "run_id": str(run_id) if run_id else None})
    await session.flush()
    return stats


def _primary_of(anchors: list[dict]) -> str | None:
    return anchor_key(anchors[0]) if anchors else None


# EV3 修订链实现在 revision.py（record_revision/attach_before_hashes/cas_supersede/check_before_hash，
# 拆分见 W3.4 棘轮口径）；service 侧只保留接线。


async def _evict_over_capacity(session: AsyncSession, tenant_id: int, mem_key: str, scope_type: int,
                               primary: str | None, mid: int, spec: dict) -> None:
    """容量：每个锚点每个键 ≤ cardinality 上限，超出淘汰 trust 最低且最久未用的（非 pinned）。"""
    cap = max_cardinality(spec)
    pool = (await session.execute(select(AgentMemory).where(
        AgentMemory.tenant_id == tenant_id, AgentMemory.mem_key == mem_key, AgentMemory.status == 1,
        AgentMemory.scope_type == scope_type))).scalars().all()
    if scope_type == 4:
        rows = [r for r in pool if r.owner_mid == mid]
    else:
        rows = [r for r in pool if _primary(r) == primary]
    if len(rows) <= cap:
        return
    victims = sorted((r for r in rows if not r.pinned), key=lambda r: (r.trust_level, r.last_used_at or r.recorded_at))
    for r in victims[: len(rows) - cap]:
        r.status, r.gmt_modify_time = 2, datetime.now(UTC)  # 容量淘汰 → superseded（只追加，保留历史〔MM4〕）
        session.add(r)


def _keyword_sim(a: str, b: str) -> float:
    """关键词相似度：2/3 字片段 Jaccard（与向量分混合，避免纯语义检索漏掉精确术语）。"""
    def grams(s: str) -> set[str]:
        return {s[i:i + n] for n in (2, 3) for i in range(len(s) - n + 1)}

    ga, gb = grams(norm_ws(a)), grams(norm_ws(b))
    return len(ga & gb) / len(ga | gb) if ga and gb else 0.0


def _expand_query(query: str) -> str:
    """查询扩展（P2-1）：CRM 软知识的稳定词面，提升「客户要注意什么」这类宽问题的召回。"""
    q = (query or "").strip()
    return f"{q} 偏好 沟通 承诺 风险 注意事项" if q else q


async def expand_anchors(session: AsyncSession, *, p: PrincipalContext, anchors: list[dict],
                        limit: int = 10) -> tuple[list[dict], dict[str, int | None]]:
    """一跳锚点扩展（P2-1）：客户 ↔ 商机/联系人；仅返回调用者有读权限的对象。

    多跳只做一跳：再深会显著放大候选与越权面，且当前记忆键只到 customer/project/contact 三层。
    """
    base, owners = await visible_anchors(session, p.tenant_id, p.user_id, p.data_scope, anchors)
    if not base:
        return [], owners
    out = list(base)
    seen = {anchor_key(a) for a in out}

    def add(atype: str, raw) -> None:
        if len(out) >= limit or raw is None:
            return
        key = f"{atype}:{raw}"
        if key in seen:
            return
        seen.add(key)
        out.append({"type": atype, "id": str(raw)})

    for a in base:
        if len(out) >= limit:
            break
        atype, aid = a["type"], a["id"]
        if atype == "customer":
            oids = (await session.execute(select(CrmOpportunity.id).where(
                CrmOpportunity.tenant_id == p.tenant_id, CrmOpportunity.customer_id == int(aid),
                CrmOpportunity.deleted_at.is_(None)).order_by(CrmOpportunity.id.desc()).limit(5))).scalars().all()
            cids = (await session.execute(select(CrmContact.id).where(
                CrmContact.tenant_id == p.tenant_id, CrmContact.customer_id == int(aid),
                CrmContact.deleted_at.is_(None)).order_by(CrmContact.id.desc()).limit(5))).scalars().all()
            for oid in oids:
                add("project", oid)
            for cid in cids:
                add("contact", cid)
        elif atype == "project":
            row = (await session.execute(select(CrmOpportunity.customer_id).where(
                CrmOpportunity.id == int(aid), CrmOpportunity.tenant_id == p.tenant_id))).scalar_one_or_none()
            if row is not None:
                add("customer", row)
                cids = (await session.execute(select(CrmContact.id).where(
                    CrmContact.tenant_id == p.tenant_id, CrmContact.customer_id == int(row),
                    CrmContact.deleted_at.is_(None)).order_by(CrmContact.id.desc()).limit(5))).scalars().all()
                for cid in cids:
                    add("contact", cid)
        elif atype == "contact":
            row = (await session.execute(select(CrmContact.customer_id).where(
                CrmContact.id == int(aid), CrmContact.tenant_id == p.tenant_id))).scalar_one_or_none()
            if row is not None:
                add("customer", row)
    visible, owners2 = await visible_anchors(session, p.tenant_id, p.user_id, p.data_scope, out)
    return visible[:limit], owners2


async def search_my_objects(session: AsyncSession, *, p: PrincipalContext, query: str,
                            k: int = 5) -> list[dict]:
    """跨对象检索（P2-1）：先按数据范围拿「我可见的客户」→ 再逐客户锚点检索记忆。

    不提供「全租户模糊搜索」；对象列表受 data_scope 约束（scope=1 仅本人负责）。"""
    if getattr(p, "is_group", False):
        return []
    conds = [CrmCustomer.tenant_id == p.tenant_id, CrmCustomer.deleted_at.is_(None)]
    if p.data_scope == 1:
        conds.append(CrmCustomer.owner_user_id == p.user_id)
    ids = (await session.execute(select(CrmCustomer.id).where(*conds)
                                 .order_by(CrmCustomer.id.desc()).limit(50))).scalars().all()
    if not ids:
        return []
    anchors = [{"type": "customer", "id": str(i)} for i in ids]
    return await search(session, p=p, anchors=anchors, query=query, k=k, include_user=False)


async def search(session: AsyncSession, *, p: PrincipalContext, anchors: list[dict], query: str,
                 k: int = 5, include_user: bool = False, expand: bool = False,
                 graph_expand: bool = False) -> list[dict]:
    """memory.search（READ）：只从**已授权对象**出发检索，不做跨对象的「全租户模糊搜索」。

    include_user：是否把调用者本人的 user scope 记忆并入结果。默认 False——对象检索的结果会被
    写入客户画像/评估事实包等**共享产物**，本人私有偏好混入即构成跨成员泄露；仅本人消费面
    （起草草稿、本人检索）显式打开。"""
    if getattr(p, "is_group", False):
        return []  # 集团视图只开放业务聚合数据，不读任何记忆正文（PRD §3.3 / MEMORY §7.2）
    if expand and anchors:
        visible, _owners = await expand_anchors(session, p=p, anchors=anchors)
    else:
        visible, _owners = await visible_anchors(session, p.tenant_id, p.user_id, p.data_scope, anchors)
    # 无锚点 + 明确要本人记忆（起草/个人偏好）：允许只查 user scope；带了锚点但全不可见 → fail-closed
    if not visible and not (include_user and not anchors):
        return []
    keys = [anchor_key(a) for a in visible]
    tokens = [t for t in p.caller_tokens if not t.startswith("p:g:")] or ["p:x"]  # 集团令牌不参与（同 K22 口径）
    epoch = await tenant_epoch(session, p.tenant_id)
    tenant_keys = await effective_keys(session, p.tenant_id)
    blocked = await blocked_keys(session, p.tenant_id)
    user_on = (await user_memory_enabled(session, p.tenant_id, p.membership_id)) if include_user else True
    embed_query = _expand_query(query) if expand else query
    qvec = (await _embed([embed_query]))[0] if embed_query.strip() else None
    anchor_cond = ("EXISTS (SELECT 1 FROM jsonb_array_elements(anchor_refs) a "
                   "WHERE (a->>'type') || ':' || (a->>'id') = ANY(:keys))")
    scope_cond = f"({anchor_cond} OR (scope_type = 4 AND owner_mid = :mid))" if include_user else anchor_cond
    # 向量相似度在召回 SQL 内计算：此前先按 trust/时间截断候选再逐行回查相似度（N+1），
    # 既漏掉语义相关但较旧的记忆，又多出 O(候选数) 次查询
    sim_col = ("CASE WHEN embedding IS NOT NULL THEN 1 - (embedding <=> CAST(:v AS vector)) END AS sim"
               if qvec is not None else "NULL AS sim")
    order_by = ("pinned DESC, sim DESC NULLS LAST, trust_level DESC, recorded_at DESC" if qvec is not None
                else "pinned DESC, trust_level DESC, recorded_at DESC")
    params: dict = {"t": p.tenant_id, "mid": p.membership_id, "tokens": tokens, "keys": keys,
                    "epoch": epoch, "lim": max(k, 1) * 6}
    if qvec is not None:
        params["v"] = json.dumps(qvec)
    rows = (await session.execute(text(f"""
        SELECT id, mem_key, scope_type, anchor_refs, owner_mid, value_text, trust_level, confidence, pinned,
               recorded_at, {sim_col}
        FROM agent_memory
        WHERE tenant_id = :t AND status = 1
          AND (expires_at IS NULL OR expires_at > now())
          AND (valid_to IS NULL OR valid_to > now())
          AND (obj_principals && :tokens OR acl_epoch < :epoch)
          AND {scope_cond}
        ORDER BY {order_by}
        LIMIT :lim"""), params)).mappings().all()
    extra_ok: dict[str, bool] = {}  # 请求未带、但记忆挂着的锚点：按数据权限复核，同一请求内只查一次

    async def _all_anchors_readable(refs: list[dict]) -> bool:
        """〔MM2〕多锚点须全部可读——按**读权限**逐个复核，而不是要求调用方恰好列全锚点。

        调用方（Agent）只带当前上下文的对象（如正在处理的项目）；记忆若另挂了客户，只要读者对该客户
        也有读权限就应召回，反之任一锚点不在数据范围内即不返回。"""
        pending = [x for x in refs if anchor_key(x) not in keys and anchor_key(x) not in extra_ok]
        if pending:
            vis, _ = await visible_anchors(session, p.tenant_id, p.user_id, p.data_scope, pending)
            vis_keys = {anchor_key(v) for v in vis}
            for x in pending:
                extra_ok[anchor_key(x)] = anchor_key(x) in vis_keys
        return all(anchor_key(x) in keys or extra_ok[anchor_key(x)] for x in refs)

    out = []
    now = datetime.now(UTC)
    for r in rows:
        if r["mem_key"] in blocked:
            continue
        spec = tenant_keys.get(r["mem_key"])
        if spec is None or spec.get("enabled") is False:
            continue  # 租户关闭的键不再召回（写入侧同样拒绝）
        if r["scope_type"] == 4 and not user_on:
            continue  # 本人已关闭「允许助手记住我的偏好」
        arefs = r["anchor_refs"] or []
        if r["scope_type"] != 4 and not await _all_anchors_readable(arefs):
            continue
        kw = _keyword_sim(query, r["value_text"]) if query.strip() else 0.0
        if qvec is not None and r["sim"] is not None:
            sim = 0.7 * float(r["sim"]) + 0.3 * kw  # 混合检索：向量召回 + 词面精确术语
        else:  # 无查询向量或该行缺向量：降级关键词相似度
            sim = kw
        ttl_s = max((expires_at_for(spec, now=now) - now).total_seconds(), 1)
        decay = 2.718281828 ** (-max(0.0, (now - r["recorded_at"]).total_seconds()) / ttl_s)  # 按键 TTL 归一
        score = 0.5 * sim + 0.2 * decay + 0.2 * int(r["trust_level"]) / 4 + 0.1 * float(r["confidence"] or 0)
        out.append({"id": str(r["id"]), "mem_key": r["mem_key"], "scope_type": r["scope_type"],
                    "anchors": arefs, "value_text": r["value_text"], "trust_level": int(r["trust_level"]),
                    "trust_label": TRUST_LABELS.get(int(r["trust_level"]), ""), "pinned": bool(r["pinned"]),
                    "recorded_at": r["recorded_at"], "similarity": round(sim, 3), "score": round(score, 4)})
    out.sort(key=lambda x: (not x["pinned"], -x["score"]))
    if query.strip() and len(out) > 1:
        from .rerank import rerank

        pool = out[: min(len(out), max(k * 2, 8))]
        ranked, _degraded = await rerank(pool, query)
        out = ranked + out[len(pool):]
        out.sort(key=lambda x: (not x["pinned"], -x["score"]))
    # V3-P1-2：1 跳关系图扩展（只做召回扩展；每条扩展仍走 visible_anchors 鉴权）
    if graph_expand and anchors and out:
        try:
            from .graph import neighbors

            nbrs = await neighbors(session, p.tenant_id, visible[:5], limit=8)
            if nbrs:
                extra = await search(session, p=p, anchors=nbrs, query=query, k=max(2, k // 2),
                                     include_user=False, expand=False, graph_expand=False)
                merged = {x["id"]: x for x in out}
                for x in extra:
                    merged.setdefault(x["id"], {**x, "graph_expanded": True})
                out = sorted(merged.values(), key=lambda x: (not x["pinned"], -x["score"]))
        except Exception:  # 图扩展失败不阻断主检索（降级在日志面）  # noqa: S110
            pass
    return out[:max(k, 1)]


async def mark_cited(session: AsyncSession, tenant_id: int, memory_ids: list[int]) -> int:
    """回答实际引用了某条记忆才刷新（〔MM〕使用刷新）：use_count/last_used_at + 按键 TTL 续期。

    只被召回、未被引用的记忆不续命——否则无用记忆会靠反复召回无限延长保留期。
    """
    ids = [int(i) for i in (memory_ids or []) if str(i).isdigit()]
    if not ids:
        return 0
    rows = (await session.execute(select(AgentMemory).where(
        AgentMemory.tenant_id == tenant_id, AgentMemory.id.in_(ids),
        AgentMemory.status == 1))).scalars().all()
    now = datetime.now(UTC)
    tenant_keys = await effective_keys(session, tenant_id)
    for r in rows:
        spec = tenant_keys.get(r.mem_key)
        if spec is not None and spec.get("enabled") is not False:
            try:
                r.expires_at = expires_at_for(spec, r.valid_to, now)
            except Exception:  # 键配置异常：只记使用，不续期  # noqa: S110
                pass
        r.use_count = int(r.use_count or 0) + 1
        r.last_used_at = now
        session.add(r)
    await session.flush()
    return len(rows)


# ── 人工治理（MEMORY §9 面板） ─────────────────────────────────────────────

def _dto(r: AgentMemory) -> dict:
    return {"id": str(r.id), "mem_key": r.mem_key, "scope_type": r.scope_type, "anchors": r.anchor_refs or [],
            "value_text": r.value_text, "trust_level": int(r.trust_level),
            "trust_label": TRUST_LABELS.get(int(r.trust_level), ""),
            "confidence": str(r.confidence) if r.confidence is not None else None, "status": int(r.status),
            "status_label": STATUS_LABELS.get(int(r.status), str(r.status)), "pinned": bool(r.pinned),
            "source_taint": int(r.source_taint or 0), "author_agent_id": r.author_agent_id,
            "evidence": r.evidence or [], "valid_to": r.valid_to, "expires_at": r.expires_at,
            "recorded_at": r.recorded_at, "use_count": int(r.use_count or 0)}


def _may_manage(p: PrincipalContext, r: AgentMemory) -> bool:
    """销售代表只可管理：自己的 user scope 记忆、或由自己（on_behalf）产生的记忆；管理员/经理可管理全部。"""
    return p.data_scope != 1 or (r.scope_type == 4 and r.owner_mid == p.membership_id) \
        or r.on_behalf == str(p.membership_id)


async def list_memories(session: AsyncSession, p: PrincipalContext, *, status: int | None = None,
                       mem_key: str | None = None, anchor: dict | None = None) -> list[dict]:
    conds = [AgentMemory.tenant_id == p.tenant_id]
    if status is not None:
        conds.append(AgentMemory.status == status)
    if mem_key:
        conds.append(AgentMemory.mem_key == mem_key)
    rows = (await session.execute(select(AgentMemory).where(*conds)
                                  .order_by(AgentMemory.id.desc()).limit(300))).scalars().all()
    if anchor and str(anchor.get("id", "")).isdigit():
        want = anchor_key({"type": anchor.get("type"), "id": str(anchor.get("id"))})
        rows = [r for r in rows if want in {anchor_key(x) for x in (r.anchor_refs or [])}]
    return [_dto(r) for r in rows if _may_manage(p, r)]


async def add_manual(session: AsyncSession, p: PrincipalContext, *, mem_key: str, value_text: str,
                    anchors: list[dict]) -> dict:
    """成员手动添加（成员陈述 = trust 2）：走同一条校验链，来源为成员本人的输入。"""
    stats = await commit_candidates(session, p=p, run_id=None, author_agent="member",
                                   sources=[{"kind": "member", "text": value_text}], source_taint=0,
                                   candidates=[{"mem_key": mem_key, "value_text": value_text,
                                                "evidence": [value_text[:80]], "anchor_refs": anchors}])
    if not stats.get("accepted"):
        if stats.get("suggestions"):
            sug = stats["suggestions"][0]
            raise MemoryError(f"与已确认的记忆重复，未重复添加（记忆 {sug['memory_id']}）", "MEMORY.DUPLICATE")
        reason = next(iter(stats.get("rejected", {})), "invalid")
        raise MemoryError(_REJECT_MESSAGES.get(reason, "候选未通过校验"), "MEMORY.REJECTED")
    row = (await session.execute(select(AgentMemory).where(
        AgentMemory.tenant_id == p.tenant_id, AgentMemory.value_hash == _value_hash(value_text),
        AgentMemory.status.in_((0, 1, 2))).order_by(AgentMemory.id.desc()))).scalars().first()
    return {**_dto(row), "stats": stats}


async def confirm(session: AsyncSession, p: PrincipalContext, memory_id: int, pin: bool = False) -> dict:
    """确认待审记忆：人工确认 = trust 4 → 生效；可同时置顶（pinned，AI 不可失效/覆盖）。"""
    r = await _load(session, p.tenant_id, memory_id)
    if not _may_manage(p, r):
        raise MemoryError("无权确认该记忆", "MEMORY.PERM_DENIED")
    if r.status not in (0, 1):
        raise MemoryError(f"仅待确认/生效的记忆可确认（当前 {STATUS_LABELS.get(int(r.status))}）", "MEMORY.STATE")
    r.status, r.trust_level, r.reviewed_by, r.reviewed_at = 1, 4, p.user_id, datetime.now(UTC)
    if pin:
        r.pinned = True
    _audit(session, p, "memory.confirm", r.id, {"pinned": pin})
    return _dto(r)


async def set_pin(session: AsyncSession, p: PrincipalContext, memory_id: int, pinned: bool) -> dict:
    r = await _load(session, p.tenant_id, memory_id)
    if not _may_manage(p, r):
        raise MemoryError("无权操作该记忆", "MEMORY.PERM_DENIED")
    r.pinned, r.gmt_modify_time = pinned, datetime.now(UTC)
    _audit(session, p, "memory.pin", r.id, {"pinned": pinned})
    return _dto(r)


async def invalidate(session: AsyncSession, p: PrincipalContext, memory_id: int, reason: str | None = None) -> dict:
    """人工失效（有依据的「事实已不成立」）；只追加，不改历史正文。"""
    r = await _load(session, p.tenant_id, memory_id)
    if not _may_manage(p, r):
        raise MemoryError("无权操作该记忆", "MEMORY.PERM_DENIED")
    if r.status != 1:
        raise MemoryError("仅生效中的记忆可失效", "MEMORY.STATE")
    r.status, r.gmt_modify_time = 3, datetime.now(UTC)
    await _record_revision(session, tenant_id=p.tenant_id, memory_id=int(r.id), kind="invalidate",
                           before_value_hash=r.value_hash, after_value_hash=r.value_hash,
                           author_agent=None, summary=(reason or "人工失效")[:200])
    _audit(session, p, "memory.invalidate", r.id, {"reason": reason})
    return _dto(r)


async def rollback_run(session: AsyncSession, p: PrincipalContext, run_id: int) -> dict:
    """按 run 批量回滚（P1-3；TOOLS §9）：该次抽取产生的记忆置 invalidated，并恢复被它取代的旧行。"""
    ids = (await session.execute(text(
        "SELECT id FROM agent_memory WHERE tenant_id = :t AND evidence @> CAST(:needle AS jsonb)"),
        {"t": p.tenant_id, "needle": json.dumps([{"run_id": str(run_id)}])})).scalars().all()
    ids = [int(i) for i in ids]
    if not ids:
        return {"run_id": str(run_id), "invalidated": 0, "restored": 0}
    invalidated_rows = (await session.execute(text(
        "UPDATE agent_memory SET status = 3, rejected_reason = :why, gmt_modify_time = now() "
        "WHERE tenant_id = :t AND id = ANY(:ids) AND status IN (0, 1) "
        "RETURNING id, value_hash"),
        {"t": p.tenant_id, "ids": ids, "why": f"rollback:{run_id}"})).all()
    invalidated = len(invalidated_rows)
    restored_rows = (await session.execute(text(
        "UPDATE agent_memory SET status = 1, superseded_by = NULL, gmt_modify_time = now() "
        "WHERE tenant_id = :t AND superseded_by = ANY(:ids) AND status = 2 "
        "RETURNING id, value_hash"),
        {"t": p.tenant_id, "ids": ids})).all()
    restored = len(restored_rows)
    for mid_, vh_ in invalidated_rows:  # EV3 修订链：回滚也是值生命周期事件
        await _record_revision(session, tenant_id=p.tenant_id, memory_id=int(mid_), kind="rollback",
                               before_value_hash=vh_, after_value_hash=vh_, run_id=int(run_id),
                               summary=f"按 run 回滚失效（run {run_id}）")
    for mid_, vh_ in restored_rows:
        await _record_revision(session, tenant_id=p.tenant_id, memory_id=int(mid_), kind="rollback",
                               before_value_hash=vh_, after_value_hash=vh_, run_id=int(run_id),
                               summary=f"按 run 回滚恢复（run {run_id}）")
    _audit(session, p, "memory.rollback", run_id,
           {"run_id": str(run_id), "invalidated": int(invalidated), "restored": int(restored)})
    await session.flush()
    return {"run_id": str(run_id), "invalidated": int(invalidated), "restored": int(restored)}


async def resolve_suggestion(session: AsyncSession, p: PrincipalContext, memory_id: int,
                             accept: bool) -> dict:
    """「记忆更新建议」卡片动作：接受 = 确认并置顶（trust 4），拒绝 = 失效（作为抽取负反馈）。"""
    if accept:
        return await confirm(session, p, memory_id, pin=True)
    return await invalidate(session, p, memory_id, reason="memory update suggestion rejected")


async def forget(session: AsyncSession, p: PrincipalContext, memory_id: int) -> dict:
    """删除权：清正文与向量，留墓碑元数据（id / 键 / 锚点 / 时间）便于审计。"""
    r = await _load(session, p.tenant_id, memory_id)
    if not _may_manage(p, r):
        raise MemoryError("无权删除该记忆", "MEMORY.PERM_DENIED")
    await session.execute(text(
        "UPDATE agent_memory SET value_text = '', value_hash = :h, embedding = NULL, evidence = '[]'::jsonb, "
        "status = 4, gmt_modify_time = now() WHERE id = :i AND tenant_id = :t"),
        {"h": hashlib.sha256(b"").hexdigest(), "i": memory_id, "t": p.tenant_id})
    await _record_revision(session, tenant_id=p.tenant_id, memory_id=int(memory_id), kind="erase",
                           before_value_hash=r.value_hash, after_value_hash=hashlib.sha256(b"").hexdigest(),
                           author_agent=None, summary="删除权行使：正文与向量清除，留墓碑")
    _audit(session, p, "memory.forget", memory_id, {})
    return {"id": str(memory_id), "status": 4}


# ── 作业（scheduler 每日；逐租户在带 app.system_job 标记的会话内执行） ───────────

async def ttl_job(session: AsyncSession, tenant_id: int) -> dict:
    """到期显式置 expired（不靠查询条件兜底——漏写条件的检索会召回过期记忆）；过期满 30 天清正文留墓碑。"""
    expired = (await session.execute(text(
        "UPDATE agent_memory SET status = 5, gmt_modify_time = now() "
        "WHERE tenant_id = :t AND status IN (0, 1) AND expires_at IS NOT NULL AND expires_at < now()"),
        {"t": tenant_id})).rowcount
    purged = (await session.execute(text(
        "UPDATE agent_memory SET value_text = '', embedding = NULL, evidence = '[]'::jsonb, status = 4, "
        "gmt_modify_time = now() WHERE tenant_id = :t AND status = 5 "
        "AND (expires_at < :cutoff OR gmt_modify_time < :cutoff)"),
        {"t": tenant_id, "cutoff": datetime.now(UTC) - timedelta(days=TOMBSTONE_GRACE_DAYS)})).rowcount
    session.add(SysAuditLog(id=new_id(), tenant_id=tenant_id, category="AI", actor_type=4, actor_id=0,
                            actor_name="system", action="memory.ttl", target_type="agent_memory",
                            after={"expired": expired, "purged": purged}))
    return {"expired": expired, "purged": purged}


async def consolidate(session: AsyncSession, tenant_id: int) -> int:
    """近重复合并（每租户每日一次）：同键同主锚点下值相同或相似 ≥ 0.92 的生效记忆只留 trust 最高的一条。
    pinned / trust 4 的行不参与（人工确认行不可被自动取代）。"""
    merged = 0
    groups = (await session.execute(text("""
        SELECT array_agg(id ORDER BY trust_level DESC, use_count DESC) AS ids,
               array_agg(value_text ORDER BY trust_level DESC, use_count DESC) AS vals
        FROM agent_memory WHERE tenant_id = :t AND status = 1 AND NOT pinned AND trust_level < 4
        -- 按**完整锚点集**分组：仅主锚相同、次锚不同的记忆不得合并——否则合并会把次锚丢掉，
        -- 既让「项目 Y 上可召回」变成「不可召回」，也放松了「多锚点全部可读」的读取约束
        GROUP BY scope_type, owner_mid, mem_key, anchor_refs HAVING count(*) > 1"""), {"t": tenant_id})).mappings().all()
    for g in groups:
        ids, vals = [int(x) for x in g["ids"]], list(g["vals"])
        keep_id = ids[0]
        keep_vec = (await session.execute(text(
            "SELECT embedding::text FROM agent_memory WHERE id = :i"), {"i": keep_id})).scalar_one_or_none()
        for other_id, val in zip(ids[1:], vals[1:]):
            dup = _value_hash(val) == _value_hash(vals[0])
            if not dup and keep_vec:
                v = (await _embed([val]))[0]
                dup = v is not None and _cosine(json.loads(keep_vec), v) >= DUP_SIMILARITY
            if dup:
                await session.execute(text(
                    "UPDATE agent_memory SET status = 2, superseded_by = :k, gmt_modify_time = now() "
                    "WHERE id = :i AND tenant_id = :t AND status = 1"), {"k": keep_id, "i": other_id, "t": tenant_id})
                merged += 1
    if merged:
        session.add(SysAuditLog(id=new_id(), tenant_id=tenant_id, category="AI", actor_type=4, actor_id=0,
                                actor_name="system", action="memory.consolidate", target_type="agent_memory",
                                after={"merged": merged}))
    return merged


__all__ = ["MEMBER_TRUST", "MemoryError", "SCOPE_TYPES", "TRUST_LABELS", "add_manual", "commit_candidates",
           "attach_before_hashes",
           "confirm", "consolidate", "data_class_of", "expand_anchors", "expires_at_for", "forget", "injection_hit", "key_spec",
           "list_memories", "load_keys", "mark_cited", "norm_ws", "resolve_suggestion", "rollback_run",
           "search", "search_my_objects", "set_pin", "ttl_job", "validate_candidate", "visible_anchors"]