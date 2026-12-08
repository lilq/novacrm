"""反馈自动回流管道（LE-P0-1；设计 v2.2 §7.5 反馈闭环 / §6.15 生产线）。

链路：ai_feedback（👍/👎/↩️）→ golden 资产变更 / Annotation Queue → nightly eval 用新 golden 集。

口径（问题清单 LE-P0-1 四步）：
- 👍 thumb_up（采纳）→ 对应 golden case 的 expected_output 更新（ai_derived.value 即被采信的输出）
- 👎 thumb_down（推翻）→ status=pending 即 Annotation Queue——**不自动改 golden**（判定不得静默
  改评测资产）；人工重写 expected_output 后经 resolve 接口落 golden
- ↩️ undo（撤销）→ 恢复 var/golden_history/ 里最近一次该 skill 的备份（回到上一版本）
- golden 文件权威位置 = `ai/skills/<domain>/<skill_id>/eval/cases.jsonl`（各 skill 自带评测集，
  eval_* runner 与 nightly 都读这里）；`ai/evals/golden/{skill_id}/cases.jsonl` 仅作历史兼容
  回退——此前只写 evals/golden 导致「反馈回流成功但 nightly 永远跑旧集」的双源分叉。
  每次变更前先备份上一版本（撤销窗口不受限——历史备份按时间戳全保留）
- 回流完成后写 var/feedback_pipeline_last.json 留痕；golden 有变更即置 `pending_eval: true`，
  nightly eval（scheduler G2 作业）读取新 golden 自然生效（golden 每次从文件加载，无缓存层）
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text

from infra.db import get_session_factory, tenant_session
from infra.log import get_logger
from infra.snowflake import new_id

log = get_logger("feedback.pipeline")

SERVER_DIR = Path(__file__).resolve().parent.parent
SKILLS_DIR = SERVER_DIR / "ai" / "skills"
GOLDEN_DIR = SERVER_DIR / "ai" / "evals" / "golden"
HISTORY_DIR = SERVER_DIR / "var" / "golden_history"
PIPELINE_STATE = SERVER_DIR / "var" / "feedback_pipeline_last.json"

VALID_RATINGS = ("thumb_up", "thumb_down", "undo")


def _golden_path(skill_id: str) -> Path:
    """解析 skill 的权威 golden 文件：skills/**/<skill 目录>/eval/cases.jsonl 优先。

    skill_id 带域前缀（如 `crm.project.capture`），目录名不带域（`project.capture`）——
    用「去掉首段域前缀」匹配目录；单源原则：runner 读 skills 路径，反馈回流必须写同一文件。
    evals/golden 仅作历史兼容回退（新 skill 不再使用，避免「回流成功但评测跑旧集」）。
    """
    dir_name = skill_id.split(".", 1)[-1]  # crm.project.capture → project.capture
    for candidate in SKILLS_DIR.rglob("*/eval/cases.jsonl"):
        if candidate.parent.parent.name in (skill_id, dir_name):
            return candidate
    return GOLDEN_DIR / skill_id / "cases.jsonl"


def _backup_golden(skill_id: str) -> Path | None:
    """golden 变更前备份上一版本（撤销窗口的「上一版」由此恢复；全量历史保留）。"""
    src = _golden_path(skill_id)
    if not src.exists():
        return None
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dst = HISTORY_DIR / f"{skill_id.replace('.', '_')}_{ts}_cases.jsonl"
    shutil.copy2(src, dst)
    return dst


def _latest_backup(skill_id: str) -> Path | None:
    prefix = skill_id.replace(".", "_")
    cands = sorted(HISTORY_DIR.glob(f"{prefix}_*_cases.jsonl"))
    return cands[-1] if cands else None


def _golden_append(skill_id: str, case: dict) -> bool:
    """golden 追加一条（👍 回流）：case_id 冲突 = 跳过（同一反馈不重复入集）。"""
    p = _golden_path(skill_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    existing = set()
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    existing.add(json.loads(line).get("case_id"))
                except ValueError:
                    continue
    if case.get("case_id") in existing:
        return False
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(case, ensure_ascii=False) + "\n")
    return True


def _case_from_feedback(row) -> dict:
    """👍 反馈 → golden case（input=用户输入/对象上下文，expected_output=被采信的 AI 输出）。"""
    value = row.value if isinstance(row.value, dict) else {}
    return {
        "case_id": f"fb_{row.id}",
        "input": {"obj_type": row.obj_type, "obj_id": str(row.obj_id),
                  "skill": row.skill_id, "source": "ai_feedback"},
        "expected_output": value,
        "meta": {"origin": "feedback_pipeline", "feedback_id": str(row.id),
                 "confidence": None, "run_id": str(row.run_id or "")},
    }


async def run_feedback_pipeline(session=None) -> dict:
    """每小时（scheduler）：扫描 pending 反馈 → golden 变更 / 队列留守 / 恢复上一版。

    返回统计；golden 有变更时 pending_eval=True（nightly eval 自动用新集跑——
    G2 nightly 从文件加载 golden，无需额外触发机制）。

    扫描通道 = **枚举活跃租户逐租户处理**（TECH 〔T3〕：novacrm_app 无 BYPASSRLS，
    无绑定的跨租户 SELECT 在 FORCE RLS 下恒 0 行——此前 owner 通道扫描是设计错误，
    实测 scanned=0；与 scheduler 既有跨租户作业同形态，scheduler/main.py `_active_tenant_ids`）。
    """
    golden_changed, stats = False, {"thumb_up": 0, "thumb_down": 0, "undo": 0, "skipped": 0}
    scanned = 0

    if session is not None:
        # 测试注入：单租户会话直扫
        rows = (await session.execute(text(
            "SELECT id, tenant_id, derived_id, obj_type, obj_id, skill_id, rating, run_id, "
            "(SELECT d.value FROM ai_derived d WHERE d.id = ai_feedback.derived_id) AS value "
            "FROM ai_feedback WHERE status = 'pending' AND deleted_at IS NULL "
            "ORDER BY id LIMIT 500"))).all()
        await _process_rows(rows, stats)
        golden_changed = stats["thumb_up"] > 0 or stats["undo"] > 0
        scanned = len(rows)
    else:
        # 逐租户（RLS 正确通道；单租户内再 LIMIT——量大时下一轮续扫）。
        # 租户枚举内联（sys_tenant 无 tenant_id 不受 RLS——scheduler/_active_tenant_ids 同款口径；
        # 不 import scheduler：worker→scheduler 是反向依赖，会成环）
        from sqlalchemy import select as _sel
        from modules.identity.models import SysTenant as _Tenant

        async with get_session_factory()() as _s:
            _tids = (await _s.execute(_sel(_Tenant.id).where(_Tenant.status != 4)
                                      .order_by(_Tenant.id))).scalars().all()
        for tid in (int(t) for t in _tids):
            try:
                async with tenant_session(tid) as s:
                    rows = (await s.execute(text(
                        "SELECT id, tenant_id, derived_id, obj_type, obj_id, skill_id, rating, run_id, "
                        "(SELECT d.value FROM ai_derived d WHERE d.id = ai_feedback.derived_id) AS value "
                        "FROM ai_feedback WHERE status = 'pending' AND deleted_at IS NULL "
                        "ORDER BY id LIMIT 200"))).all()
                    changed = await _process_rows(rows, stats)
                    golden_changed = golden_changed or changed
                    scanned += len(rows)
                    if rows:
                        await s.commit()
            except Exception as exc:  # 单租户失败不阻断整批（其余租户继续）
                await log.aerror("feedback pipeline tenant failed", tenant=tid, error=str(exc))
                stats["skipped"] += len(rows) if rows else 1

    PIPELINE_STATE.parent.mkdir(parents=True, exist_ok=True)
    PIPELINE_STATE.write_text(json.dumps(
        {"ran_at": datetime.now(timezone.utc).isoformat(), "scanned": scanned,
         "golden_changed": golden_changed, "pending_eval": golden_changed, **stats},
        ensure_ascii=False), encoding="utf-8")
    if golden_changed:
        await log.ainfo("feedback pipeline: golden changed——nightly eval 将用新集跑",
                        stats=stats)
    return {"scanned": scanned, "golden_changed": golden_changed, **stats}


async def _process_rows(rows, stats: dict) -> bool:
    """处理一批 pending 反馈行（返回 golden 是否有变更）。👍→golden / 👎→队列留守 / ↩️→恢复。"""
    golden_changed = False
    for r in rows:
        fid, rating = int(r.id), r.rating
        if rating not in VALID_RATINGS:
            stats["skipped"] += 1
            continue
        if rating == "thumb_down":
            # Annotation Queue：留守 pending（人工重写 expected_output 后经 resolve 落 golden）——
            # 这里只计数出数；不得静默改 golden（判定可审计原则）
            stats["thumb_down"] += 1
            continue
        try:
            if rating == "thumb_up" and r.value:
                bak = _backup_golden(r.skill_id)
                added = _golden_append(r.skill_id, _case_from_feedback(r))
                res = f"golden_updated(backup={bak.name if bak else 'none'})" if added \
                    else "golden_case_exists"
                golden_changed = golden_changed or added
            elif rating == "undo":
                bak = _latest_backup(r.skill_id)
                if bak:
                    dst = _golden_path(r.skill_id)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(bak, dst)
                    res = f"golden_restored(backup={bak.name})"
                    golden_changed = True
                else:
                    res = "no_backup_to_restore"
            else:  # thumb_up 但 value 缺失（derived 已重算覆盖）→ 无从回流，显式关单
                res = "no_derived_value"
            from infra.db import tenant_session as _ts

            async with _ts(int(r.tenant_id)) as s:
                await s.execute(text(
                    "UPDATE ai_feedback SET status='resolved', resolution=:res, "
                    "resolved_at=now(), gmt_modify_time=now() WHERE id=:f"),
                    {"res": res, "f": fid})
                await s.commit()
            stats["thumb_up" if rating == "thumb_up" else "undo"] += 1
        except Exception as exc:  # 单条失败不阻断整批（下一轮重扫仍 pending）
            await log.aerror("feedback pipeline row failed", feedback=fid, error=str(exc))
            stats["skipped"] += 1
    return golden_changed


async def resolve_feedback(session, tenant_id: int, feedback_id: int, actor: tuple[int, str],
                           expected_output: dict | None) -> dict:
    """Annotation Queue 人工出队（👎 重写后）：expected_output 落 golden + 关单。

    判定可审计：人工重写走显式接口留痕（resolved_by/resolution），不经任何自动路径改 golden。
    """
    async with tenant_session(tenant_id) as s:
        row = (await s.execute(text(
            "SELECT id, tenant_id, skill_id, rating, status FROM ai_feedback "
            "WHERE id=:f AND tenant_id=:t AND deleted_at IS NULL"),
            {"f": feedback_id, "t": tenant_id})).first()
        if row is None:
            raise ValueError("feedback 不存在")
        if row.status == "resolved":
            return {"feedback_id": str(feedback_id), "status": "resolved", "note": "已出队"}
        res = "queue_resolved_without_golden"
        if expected_output is not None:
            bak = _backup_golden(row.skill_id)
            added = _golden_append(row.skill_id, {
                "case_id": f"fb_{feedback_id}",
                "input": {"skill": row.skill_id, "source": "annotation_queue"},
                "expected_output": expected_output,
                "meta": {"origin": "annotation_queue", "feedback_id": str(feedback_id),
                         "rewritten_by": actor[0]},
            })
            res = f"golden_updated(backup={bak.name if bak else 'none'})" if added \
                else "golden_case_exists"
        await s.execute(text(
            "UPDATE ai_feedback SET status='resolved', resolution=:res, expected_output="
            "CAST(:eo AS jsonb), resolved_at=now(), gmt_modify_time=now(), "
            "modifier_id=:u, modifier_name=:n WHERE id=:f AND tenant_id=:t"),
            {"res": res, "eo": json.dumps(expected_output, ensure_ascii=False)
             if expected_output is not None else None,
             "u": actor[0], "n": actor[1], "f": feedback_id, "t": tenant_id})
        await s.commit()
    return {"feedback_id": str(feedback_id), "status": "resolved", "resolution": res}


async def record_feedback(session, *, tenant_id: int, user_id: int, realname: str,
                          derived_id: int, rating: str, comment: str | None,
                          run_id: int | None = None) -> dict:
    """反馈落表（👍/👎/↩️ 三态词表校验；同对象同 rating 唯一——重复反馈幂等返回首条）。"""
    if rating not in VALID_RATINGS:
        raise ValueError(f"非法 rating：{rating}（权威词表 {VALID_RATINGS}）")
    fid = new_id()
    async with tenant_session(tenant_id) as s:
        row = (await s.execute(text(
            "SELECT id, obj_type, obj_id, skill_id, skill_version, agent_id, run_id "
            "FROM ai_derived WHERE id=:d AND tenant_id=:t AND deleted_at IS NULL"),
            {"d": derived_id, "t": tenant_id})).first()
        if row is None:
            raise ValueError("派生层记录不存在（反馈必须回指一条 AI 判断结果）")
        await s.execute(text(
            "INSERT INTO ai_feedback (id, tenant_id, derived_id, obj_type, obj_id, skill_id, "
            "skill_version, agent_id, run_id, rating, comment, creator_id, creator_name) "
            "VALUES (:id, :t, :d, :ot, :oi, :sk, :sv, :ag, :r, :ra, :c, :u, :n) "
            "ON CONFLICT DO NOTHING"),
            {"id": fid, "t": tenant_id, "d": derived_id, "ot": row.obj_type, "oi": int(row.obj_id),
             "sk": row.skill_id, "sv": row.skill_version, "ag": row.agent_id,
             "r": run_id or row.run_id, "ra": rating, "c": (comment or "")[:500],
             "u": user_id, "n": realname})
        await s.commit()
    return {"feedback_id": str(fid), "rating": rating, "status": "pending",
            "note": "👍 采纳将回流 golden；👎 进入 Annotation Queue；↩️ 恢复上一版本 golden"}
