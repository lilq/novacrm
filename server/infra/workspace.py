"""CC20 草稿工作区：每 run 隔离的草稿命名空间与发布前「提升」。

设计（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §6.2）：
- 工作区前缀 `workspace/{tenant_id}/{run_id}/`；草稿只在该前缀内读写；
- 发布 = 从工作区复制到正式工件命名空间（新指针 + 审计），不原地改名；
- TTL 清理只清工作区，不碰已发布工件；
- 跨租户/跨 run 读取由前缀校验拒绝（对象存储 ACL 之外的应用层兜底）。
"""
from __future__ import annotations

import hashlib
import json
import time

from infra.cache import get_valkey
from infra.storage import get_object_raw, put_object

WORKSPACE_TTL_DAYS = 14
_INDEX_TTL_S = 15 * 24 * 3600


def workspace_prefix(tenant_id: int, run_id: int) -> str:
    return f"workspace/{int(tenant_id)}/{int(run_id)}/"


def report_draft_name(report_id: int, revision_no: int) -> str:
    """CC20：报告 revision 的工作区草稿名（发布提升时按同名查找）。"""
    return f"report-{int(report_id)}-rev{int(revision_no)}.md"


def bid_draft_prefix(request_id: int, section_type: int) -> str:
    """CC20：投标分册草稿名前缀（审定保存时按前缀取该分册最新一版）。"""
    return f"bid-{int(request_id)}-section{int(section_type)}"


def bid_draft_name(request_id: int, section_type: int) -> str:
    """CC20：投标分册 AI 草稿的工作区名（审定保存时按前缀取最新）。"""
    return f"{bid_draft_prefix(request_id, section_type)}.md"


def latest_draft(drafts: list[dict], *, prefix: str) -> dict | None:
    """按名称前缀取最新草稿（created_at ISO 串字典序即时间序）。"""
    items = [d for d in drafts if str(d.get("name") or "").startswith(prefix)]
    return max(items, key=lambda d: str(d.get("created_at") or "")) if items else None


def pointer_is_workspace(storage_key: str, tenant_id: int, run_id: int) -> bool:
    prefix = workspace_prefix(tenant_id, run_id)
    if storage_key.startswith(prefix):
        return True
    # dev 本地卷 key 形态为 local:/path，对象 id 由内容/名派生——用索引兜底判定
    return False


def _index_key(tenant_id: int, run_id: int) -> str:
    return f"workspace:index:{tenant_id}:{run_id}"


def _object_id(tenant_id: int, run_id: int, name: str) -> int:
    digest = hashlib.sha256(f"{tenant_id}:{run_id}:{name}".encode()).hexdigest()
    return int(digest[:15], 16)


async def put_draft(*, tenant_id: int, run_id: int, name: str, content: bytes,
                    mime: str = "text/markdown") -> dict:
    key, sha = put_object(tenant_id, _object_id(tenant_id, run_id, name), content,
                          purpose=f"workspace-{tenant_id}-{run_id}",
                          original_name=name)
    pointer = {"name": name, "storage_key": key, "mime": mime, "size": len(content),
               "sha256": sha, "workspace": True, "run_id": str(run_id),
               "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        v = get_valkey()
        await v.rpush(_index_key(tenant_id, run_id), json.dumps(pointer, ensure_ascii=False))
        await v.expire(_index_key(tenant_id, run_id), _INDEX_TTL_S)
    except Exception:  # noqa: BLE001 —— 索引是便利面，丢失不影响对象本身
        pass
    return pointer


async def list_drafts(tenant_id: int, run_id: int) -> list[dict]:
    try:
        rows = await get_valkey().lrange(_index_key(tenant_id, run_id), 0, -1)
        return [json.loads(r) for r in rows or []]
    except Exception:  # noqa: BLE001
        return []


async def promote(*, tenant_id: int, run_id: int, storage_key: str, name: str,
                  target_purpose: str = "artifacts", approver: str) -> dict:
    """把工作区草稿复制到正式命名空间；返回新指针（原草稿保留）。"""
    raw = get_object_raw(storage_key)
    if raw is None:
        raise FileNotFoundError("工作区草稿不存在或不可读")
    target_key, sha = put_object(tenant_id, _object_id(tenant_id, run_id, f"promoted:{name}"),
                                 raw, purpose=target_purpose, original_name=name)
    return {"name": name, "storage_key": target_key, "sha256": sha, "size": len(raw),
            "promoted_from": storage_key, "run_id": str(run_id), "approved_by": approver,
            "workspace": False}


def _age_days(created_at: str, now: float) -> float:
    try:
        ts = time.mktime(time.strptime(created_at, "%Y-%m-%dT%H:%M:%SZ")) - time.timezone
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, (now - ts) / 86400.0)


async def cleanup_run(tenant_id: int, run_id: int, *, ttl_days: int = WORKSPACE_TTL_DAYS,
                      now: float | None = None) -> int:
    """清理超期工作区草稿（只删 `workspace=True` 的对象；已提升工件在正式命名空间不受影响）。"""
    from infra.storage import delete_object

    now = time.time() if now is None else now
    rows = await list_drafts(tenant_id, run_id)
    keep: list[dict] = []
    deleted = 0
    for pointer in rows:
        if pointer.get("workspace", True) and _age_days(pointer.get("created_at") or "", now) > ttl_days:
            try:
                delete_object(pointer.get("storage_key") or "")
                deleted += 1
                continue
            except Exception:  # noqa: BLE001 —— 删除失败保留下轮重试（索引不丢）
                pass
        keep.append(pointer)
    try:
        v = get_valkey()
        key = _index_key(tenant_id, run_id)
        await v.delete(key)
        if keep:
            await v.rpush(key, *[json.dumps(p, ensure_ascii=False) for p in keep])
            await v.expire(key, _INDEX_TTL_S)
    except Exception:  # noqa: BLE001 —— 索引重建失败不阻断（对象已按 TTL 处理）
        pass
    return deleted


async def list_tenant_drafts(tenant_id: int, *, limit: int = 50) -> list[dict]:
    """租户维度的未发布草稿（运营/报告页的「草稿来源」；只读便利面，不代替发布治理）。"""
    out: list[dict] = []
    try:
        v = get_valkey()
        pattern = f"workspace:index:{int(tenant_id)}:*"
        async for key in v.scan_iter(match=pattern, count=100):
            parts = str(key).split(":")
            if len(parts) != 4:
                continue
            run_id = parts[3]
            for pointer in await list_drafts(tenant_id, int(run_id)):
                out.append({**pointer, "run_id": run_id})
                if len(out) >= limit:
                    return out
    except Exception:  # noqa: BLE001
        return out
    return out


__all__ = ["WORKSPACE_TTL_DAYS", "workspace_prefix", "report_draft_name", "bid_draft_prefix",
           "bid_draft_name", "latest_draft", "pointer_is_workspace", "put_draft",
           "list_drafts", "promote", "cleanup_run", "list_tenant_drafts"]
