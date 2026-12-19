"""CC1/CC2 元工具 handler（从 tool_handlers.py 抽出，控制主文件大小棘轮）。

- artifact.get：按 file_ref 回查工具结果全文（同租户/同 run）
- skill.load：按需加载技能正文/附件（L2/L3）
- tool.search：检索工具目录并返回 schema（deferred → active）
"""
from __future__ import annotations

import asyncio
import os

from pathlib import Path

from ai.tools.registry import ToolBadArgs, ToolCallContext, ToolPermDenied, ToolUpstream
from infra.db import tenant_session


async def artifact_get(ctx: ToolCallContext, args: dict) -> dict:
    """CC2 artifact.get：按 file_ref 回查工具结果全文（同租户/同 run，分片）。"""
    from infra.config import get_settings
    from infra.storage import get_object_raw

    ref = str(args.get("file_ref") or "").strip()
    if not ref:
        raise ToolBadArgs("file_ref 不能为空")
    try:
        offset = max(0, int(args.get("offset") or 0))
    except (TypeError, ValueError):
        offset = 0
    try:
        limit = int(args.get("limit") or 8000)
    except (TypeError, ValueError):
        limit = 8000
    limit = max(1, min(limit, 8000))

    raw: bytes | None = None
    if ref.startswith("tool-results/"):
        if not ref.startswith(f"tool-results/{ctx.tenant_id}/"):
            raise ToolPermDenied("file_ref 不属于当前租户（ARTIFACT.FORBIDDEN）",
                                 reason_code="ARTIFACT.FORBIDDEN",
                                 hint="只能回查本租户/本 run 产生的工具结果")
        raw = await asyncio.to_thread(get_object_raw, ref)
    else:
        settings = get_settings()
        if ref.startswith("local:"):
            p = Path(ref[6:]).resolve()
        elif os.path.isabs(ref):
            p = Path(ref).resolve()
        else:
            raise ToolBadArgs("file_ref 形态非法（需 tool-results/ 前缀、local: 或绝对路径）")
        roots = [
            (Path(settings.upload_dir) / str(ctx.tenant_id)).resolve(),
            (Path(settings.large_results_dir) / str(ctx.tenant_id)).resolve(),
        ]
        if not any(str(p).startswith(str(r) + os.sep) for r in roots):
            raise ToolPermDenied("file_ref 路径越出租户目录（ARTIFACT.FORBIDDEN）",
                                 reason_code="ARTIFACT.FORBIDDEN",
                                 hint="只能回查本租户/本 run 产生的工具结果")
        try:
            raw = await asyncio.to_thread(p.read_bytes)
        except OSError as exc:
            raise ToolUpstream(f"file_ref 读取失败：{exc}") from exc
    if raw is None:
        raise ToolUpstream("file_ref 不存在或对象存储不可达（ARTIFACT.NOT_FOUND）")
    text = raw.decode("utf-8", errors="replace")
    chunk = text[offset:offset + limit]
    next_offset = offset + len(chunk)
    return {
        "content": chunk,
        "offset": offset,
        "next_offset": next_offset if next_offset < len(text) else None,
        "chars": len(text),
        "note": "仅返回本租户/本 run 的结果；写入仍须走 ToolRegistry 完整判定链",
    }


async def skill_load(ctx: ToolCallContext, args: dict) -> dict:
    """CC1 skill.load：按需加载技能正文/附件（L2/L3）。

    只返回调用方 Agent 有权使用的技能：统一走 resolve_skill（状态机 + overlay + agent 归属）；
    租户 overlay 的 deny/max_effect 收窄继续生效。正文/附件只读，不触发任何业务写。
    """
    from ai.skill_registry import SkillNotAvailable, resolve_skill

    skill_id = str(args.get("skill_id") or "").strip()
    if not skill_id:
        raise ToolBadArgs("skill_id 不能为空")
    version = str(args.get("version") or "").strip() or None
    include_refs = bool(args.get("include_refs", False))
    async with tenant_session(ctx.tenant_id) as s:
        from modules.identity.service import is_flag_on

        if await is_flag_on(ctx.tenant_id, "ff_skill_packages"):
            from ai.packages.loader import package_only_enabled, skill_entitled

            if not await skill_entitled(
                    s, ctx.tenant_id, skill_id,
                    require_package=await package_only_enabled(ctx.tenant_id)):
                raise ToolPermDenied(
                    f"技能 {skill_id} 不在已安装技能包内（PACKAGE.SKILL_NOT_ENTITLED）",
                    reason_code="PACKAGE.SKILL_NOT_ENTITLED",
                    hint="当前租户启用了技能包准入；请安装包含该技能的包或联系管理员")
        try:
            resolved = await resolve_skill(s, ctx.tenant_id, skill_id, version=version,
                                            agent_id=ctx.agent_id or None)
        except SkillNotAvailable as exc:
            raise ToolPermDenied(
                f"技能不可装配：{exc}",
                reason_code=getattr(exc, "code", "SKILL.NOT_ASSEMBLABLE"),
                hint="该技能未激活/被隔离/未授权当前 Agent；请改用已授权技能或结束并上报",
            ) from exc
    if resolved.disabled:
        raise ToolPermDenied("技能已被租户关闭（SKILL.DISABLED）", reason_code="SKILL.DISABLED",
                             hint="请改用其他技能或联系租户管理员")
    out = {
        "skill_id": resolved.spec.skill_id,
        "version": resolved.version,
        "body": resolved.body.strip(),
        "max_effect": resolved.max_effect,
        "data_classes": list(resolved.spec.data_classes),
        "tools_allow": list(resolved.tools_allow),
        "context_budget_tokens": int(resolved.spec.context_budget_tokens),
        "state": resolved.state,
        "gray": bool(resolved.gray),
    }
    if include_refs:
        from ai.skill_loader import load_references

        out["references"] = load_references(resolved.spec)
    return out


async def tool_search(ctx: ToolCallContext, args: dict) -> dict:
    """CC1 tool.search：检索工具目录并返回 schema，供本轮激活 deferred 工具。

    硬白名单：命中集合先按当前技能 tools_allow 过滤，再逐个走 registry.decide 四源判定；
    检索本身不放宽 effect/密级/污点，结果仍需经 ToolRegistry.call 执行。
    """
    from ai.tools.catalog import search_registry
    from ai.tools.registry import get_registry

    query = str(args.get("query") or "").strip()
    if not query:
        raise ToolBadArgs("query 不能为空")
    try:
        k = int(args.get("k") or 5)
    except (TypeError, ValueError):
        k = 5
    reg = get_registry()
    allowed = set(ctx.skill_tools_allow) if ctx.skill_tools_allow else None
    max_effect = ctx.skill_max_effect.value if ctx.skill_max_effect is not None else None
    matches = search_registry(reg, query, k=k, allowed_ids=allowed, max_effect=max_effect)
    out: list[dict] = []
    for m in matches:
        try:
            spec = reg.get(str(m.get("tool_id") or ""))
        except Exception:  # noqa: BLE001 —— 目录与注册表短暂不一致时跳过
            continue
        decision = reg.decide(ctx, spec)
        if not decision.allowed:
            continue
        m["effect"] = decision.effect.value
        out.append(m)
    total_deferred = sum(1 for spec in reg.list_specs() if spec.get("deferred"))
    return {"matches": out, "total_deferred": total_deferred,
            "note": "命中工具还需通过 ToolRegistry.call 的完整判定链；检索不放宽任何权限"}


async def ask_user(ctx: ToolCallContext, args: dict) -> dict:
    """CC7 ask_user：run 内提问（工具只产标记，挂起/限额由调度层执行）。

    安全口径：问题/选项经 PII 掩码并截断——不把工具结果正文、L3/L4 原文带进交互面；
    答案按 Z7（数据）处理，不提升权限、不解除污点。
    """
    from ai.questions import (MAX_TIMEOUT_S, MIN_TIMEOUT_S, OPTION_MAX_CHARS,
                              QUESTION_MAX_CHARS, DEFAULT_TIMEOUT_S)
    from infra.otel import redact_text

    question = redact_text(args.get("question"), limit=QUESTION_MAX_CHARS).strip()
    if not question:
        raise ToolBadArgs("question 不能为空")
    raw_options = args.get("options") or []
    options: list[str] = []
    if isinstance(raw_options, list):
        for item in raw_options[:4]:
            text = redact_text(item, limit=OPTION_MAX_CHARS).strip()
            if text:
                options.append(text)
    try:
        timeout_s = int(args.get("timeout_s") or DEFAULT_TIMEOUT_S)
    except (TypeError, ValueError):
        timeout_s = DEFAULT_TIMEOUT_S
    timeout_s = max(MIN_TIMEOUT_S, min(MAX_TIMEOUT_S, timeout_s))
    return {
        "ask_user": True,
        "question": question,
        "options": options,
        "allow_free_text": bool(args.get("allow_free_text", True)),
        "timeout_s": timeout_s,
        "note": "run 将挂起等待回答；回答后从当前步骤继续（不消耗 turn）",
    }


async def mcp_resource_read(ctx: ToolCallContext, args: dict) -> dict:
    """CC14 MCP resource 读取（只读；两段闸 + per-agent 授权 + 结果 taint）。"""
    from infra.mcp_client import McpError, read_resource
    from modules.identity.service import is_flag_on

    if not await is_flag_on(ctx.tenant_id, "ff_mcp_resources"):
        raise ToolPermDenied("MCP resources 未启用（ff_mcp_resources）",
                             reason_code="MCP.DISABLED",
                             hint="请管理员开启 ff_mcp_resources，或改用 mcp.call 试点面")
    try:
        server_id = int(args.get("server_id"))
    except (TypeError, ValueError) as exc:
        raise ToolBadArgs("server_id 必须是整数") from exc
    uri = str(args.get("uri") or "").strip()
    if not uri:
        raise ToolBadArgs("uri 不能为空")
    try:
        async with tenant_session(ctx.tenant_id) as s:
            return await read_resource(s, tenant_id=ctx.tenant_id, server_id=server_id,
                                       uri=uri, agent_id=ctx.agent_id or None)
    except McpError as exc:
        raise ToolPermDenied(str(exc), reason_code="MCP.DENIED",
                             hint="该 server/resource 未授权或已被隔离；请联系管理员复审") from exc
    except Exception as exc:  # noqa: BLE001
        raise ToolUpstream(f"MCP resource 读取失败：{str(exc)[:200]}") from exc


async def mcp_prompt_get(ctx: ToolCallContext, args: dict) -> dict:
    """CC14 MCP prompt 模板获取（只读；只透传参数，不执行模板）。"""
    from infra.mcp_client import McpError, get_prompt
    from modules.identity.service import is_flag_on

    if not await is_flag_on(ctx.tenant_id, "ff_mcp_resources"):
        raise ToolPermDenied("MCP prompts 未启用（ff_mcp_resources）",
                             reason_code="MCP.DISABLED",
                             hint="请管理员开启 ff_mcp_resources，或改用 mcp.call 试点面")
    try:
        server_id = int(args.get("server_id"))
    except (TypeError, ValueError) as exc:
        raise ToolBadArgs("server_id 必须是整数") from exc
    name = str(args.get("name") or "").strip()
    if not name:
        raise ToolBadArgs("name 不能为空")
    try:
        async with tenant_session(ctx.tenant_id) as s:
            return await get_prompt(s, tenant_id=ctx.tenant_id, server_id=server_id,
                                    name=name, arguments=dict(args.get("arguments") or {}),
                                    agent_id=ctx.agent_id or None)
    except McpError as exc:
        raise ToolPermDenied(str(exc), reason_code="MCP.DENIED",
                             hint="该 server/prompt 未授权或已被隔离；请联系管理员复审") from exc
    except Exception as exc:  # noqa: BLE001
        raise ToolUpstream(f"MCP prompt 获取失败：{str(exc)[:200]}") from exc


HANDLERS_META = {
    "artifact.get": artifact_get,
    "skill.load": skill_load,
    "tool.search": tool_search,
    "ask_user": ask_user,
    "mcp.resource.read": mcp_resource_read,
    "mcp.prompt.get": mcp_prompt_get,
}

__all__ = ["artifact_get", "skill_load", "tool_search", "ask_user", "mcp_resource_read",
           "mcp_prompt_get", "HANDLERS_META"]
