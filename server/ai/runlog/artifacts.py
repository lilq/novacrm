"""大产物外存 + 指针事件（M8 / ADR-056）：claim-check 模式的事件流侧落点。

字节进对象存储（SeaweedFS S3 / dev 本地卷，`infra/storage.put_object` 同一载体），
事件只记指针（uri/version/mime/size）——工件库 = `ARTIFACT_WRITTEN` 指针事件的折叠，
版本严格递增（同名 = 现存最大 + 1，删中间版本不致覆盖，对齐 prodagent `blob.py:70`）。
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable

from ai.runlog.events import KIND_ARTIFACT_WRITTEN, args_digest

# store(name, content, mime) -> storage_key（infra/storage.put_object 的适配回调）
StoreFn = Callable[[str, bytes, str], Awaitable[str]]


async def _existing_versions(recorder, name: str) -> list[int]:
    """同名工件已落事件的版本号（内存 sink 直接过滤；DB 形态查 payload）。"""
    sink = getattr(recorder, "_sink", None)
    if sink is not None and hasattr(sink, "events"):
        return sorted(int(e.payload.get("version") or 0) for e in sink.events
                      if e.kind == KIND_ARTIFACT_WRITTEN and (e.payload or {}).get("name") == name)
    session = getattr(recorder, "_session", None)
    if session is None:
        return []
    from sqlalchemy import text

    rows = (await session.execute(text(
        "SELECT payload->>'version' AS v FROM ai_run_events "
        "WHERE run_id = :r AND kind = 'ARTIFACT_WRITTEN' AND payload->>'name' = :n"),
        {"r": recorder.run_id, "n": name})).scalars().all()
    return sorted(int(v or 0) for v in rows)


async def store_artifact(recorder, *, name: str, content: bytes, mime: str,
                         store: StoreFn, workspace: bool = False,
                         tenant_id: int | None = None,
                         run_id: int | None = None) -> dict | None:
    """落盘 + 指针事件。返回指针（off 态返回 None——事件流关闭时不落盘不记录）。

    版本 = 同名现存最大 + 1（严格递增）；content 的 sha256 前 16 位作为 digest 一并留痕。
    CC20：`workspace=true` 时 name 加 `workspace/{tenant_id}/{run_id}/` 前缀（草稿隔离，
    进对象存储的工作区命名空间；发布提升走 `infra.workspace.promote`）。
    """
    if recorder.backend == "off":
        return None
    effective_name = name
    if workspace:
        tid = int(tenant_id if tenant_id is not None else getattr(recorder, "tenant_id", 0) or 0)
        rid = int(run_id if run_id is not None else getattr(recorder, "run_id", 0) or 0)
        effective_name = f"workspace/{tid}/{rid}/{name.lstrip('/')}"
    versions = await _existing_versions(recorder, effective_name)
    version = (versions[-1] if versions else 0) + 1
    storage_key = await store(effective_name, content, mime)
    pointer = {"name": effective_name, "version": version, "uri": storage_key, "mime": mime,
               "size": len(content), "digest": args_digest(content.hex()),
               "workspace": bool(workspace)}
    await recorder.append(KIND_ARTIFACT_WRITTEN, pointer)
    return pointer


def fold_artifacts(events: list) -> dict[str, list[dict]]:
    """指针事件 → 工件库（name → 版本化指针列表；折叠视图，M8 验收口径）。"""
    out: dict[str, list[dict]] = {}
    for ev in events:
        if ev.kind != KIND_ARTIFACT_WRITTEN:
            continue
        name = str((ev.payload or {}).get("name") or "")
        if not name:
            continue
        out.setdefault(name, []).append(ev.payload)
    for name in out:
        out[name].sort(key=lambda p: int(p.get("version") or 0))
    return out


__all__ = ["store_artifact", "fold_artifacts", "StoreFn"]
