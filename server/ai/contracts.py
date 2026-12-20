"""契约冻结加载与校验（GATE-0；BUILD_CONTRACTS §1，ADR-023）。

- 8 项契约以 YAML + 代码 schema 定死字段名与语义；未知键报错（fail-closed）
- contract_version 变更必须有递增与兼容说明（TECH §1.4 判据；CI 断言见 scripts/check_contracts.py）
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

CONFIG_DIR = Path(__file__).resolve().parent / "config"

# Effect 权威枚举（TOOLS §3.2）：禁止私扩，无 SUGGEST
EFFECTS = ("READ", "AUTO_WRITE", "CONFIRM_WRITE", "FORBIDDEN")
# Effect 上限/宽松序（「只降不升」的唯一基准，数值越大越宽松）：
#   FORBIDDEN(0) < READ(1) < CONFIRM_WRITE(2) < AUTO_WRITE(3)
# 2026-12-05 修复：此前按 READ < AUTO_WRITE < CONFIRM_WRITE < FORBIDDEN 排序，导致
#   - max_effect=CONFIRM_WRITE 的 Agent/Skill/overlay **放行 AUTO_WRITE**（自动写越权）；
#   - max_effect=AUTO_WRITE 的 Agent 反而被 CONFIRM_WRITE 工具拒绝（功能不可用）；
#   - 叠加 overlay 到 FORBIDDEN（更严）被误判为放宽而拒绝。
# CONFIRM_WRITE 是「人确认后写」，比 AUTO_WRITE 保守；FORBIDDEN 是「全禁」的 cap，最严。
EFFECT_ORDER = {"FORBIDDEN": 0, "READ": 1, "CONFIRM_WRITE": 2, "AUTO_WRITE": 3}
STRENGTHS = ("explicit", "inferred", "not_admitted")


class ContractError(Exception):
    """契约违反（未知键/缺字段/枚举非法）一律抛错，不做静默降级。"""


@dataclass
class GlobalForbidden:
    contract_version: int
    ops: list[str] = field(default_factory=list)
    forbid_effects: list[str] = field(default_factory=list)
    config_overridable: bool = False


def _load_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ContractError(f"{path.name}: 顶层必须是映射")
    return data


def _reject_unknown_keys(data: dict, allowed: set[str], name: str) -> None:
    unknown = set(data.keys()) - allowed
    if unknown:
        raise ContractError(f"{name}: 未知键 {sorted(unknown)}（fail-closed，禁静默忽略）")


@lru_cache
def load_global_forbidden() -> GlobalForbidden:
    """G0-3：人工把关清单。先于任何工具注册生效（I0）。"""
    data = _load_yaml(CONFIG_DIR / "global_forbidden.yaml")
    _reject_unknown_keys(data, {"contract_version", "ops", "forbid_effects", "config_overridable"},
                         "global_forbidden.yaml")
    if not data["ops"]:
        raise ContractError("global_forbidden.yaml: ops 不可为空（G0-3 要求 10 项）")
    return GlobalForbidden(
        contract_version=int(data["contract_version"]), ops=list(data["ops"]),
        forbid_effects=list(data.get("forbid_effects", ["AUTO_WRITE", "CONFIRM_WRITE"])),
        config_overridable=bool(data.get("config_overridable", False)))


@lru_cache
def load_endpoints() -> list[dict]:
    """G0-6：模型端点登记表。未登记/kind=dev（生产）/缺 data_class_max 即拒。"""
    data = _load_yaml(CONFIG_DIR / "model_endpoints.yaml")
    _reject_unknown_keys(data, {"contract_version", "endpoints"}, "model_endpoints.yaml")
    allowed = {
        "endpoint_id", "kind", "provider", "ctx_window", "out_max", "capabilities",
        "serving", "data_policy_fit", "status", "weight_revision", "sha256", "max_concurrency",
        "model", "base_url", "api_key_env", "streaming", "structured_json", "tool_calling",
        "first_token_p95_ms", "data_class_max", "tier", "byok", "enable_thinking", "chat_template",
    }
    out = []

    def _check_ep(ep: dict, fname: str) -> None:
        if not ep.get("endpoint_id") or ep.get("ctx_window") is None:
            raise ContractError(f"{fname}: endpoint_id / ctx_window 必填")
        dcm = ep.get("data_class_max")
        if isinstance(dcm, bool) or not isinstance(dcm, int) or not 1 <= dcm <= 3:
            raise ContractError(
                f"{fname}: {ep.get('endpoint_id')} data_class_max 必填且为 1–3 整数（实际 {dcm!r}）")

    for ep in data.get("endpoints", []):
        _reject_unknown_keys(ep, allowed, "model_endpoints.yaml")
        _check_ep(ep, "model_endpoints.yaml")
        if ep.get("kind") == "dev":  # 生产路由配置禁 dev 端点（双保险，扫描另见 check_manifest）
            raise ContractError(f"model_endpoints.yaml: {ep['endpoint_id']} kind=dev 禁入生产配置（〔O72〕）")
        out.append(ep)

    # 开发档合并加载（仅非 prod 环境；dev 文件缺失不报错——生产 CI 无此文件也合法）
    if os.environ.get("NOVA_ENV", "dev") != "prod":
        dev_path = CONFIG_DIR / "model_endpoints.dev.yaml"
        if dev_path.exists():
            dev = _load_yaml(dev_path)
            _reject_unknown_keys(dev, {"contract_version", "endpoints"}, "model_endpoints.dev.yaml")
            for ep in dev.get("endpoints", []):
                _reject_unknown_keys(ep, allowed, "model_endpoints.dev.yaml")
                _check_ep(ep, "model_endpoints.dev.yaml")
                if ep.get("kind") != "dev":
                    raise ContractError(f"model_endpoints.dev.yaml: {ep['endpoint_id']} 必须是 kind=dev（prod 端点请登记主文件）")
                out.append(ep)
    return out


def get_endpoint(endpoint_id: str) -> dict:
    for ep in load_endpoints():
        if ep["endpoint_id"] == endpoint_id:
            return ep
    raise ContractError(f"未登记的 endpoint_id: {endpoint_id}（G0-6 拒绝未登记调用）")


@lru_cache
def load_admission() -> list[dict]:
    """C-05：触发强度准入表。inferred 永不升级为 explicit（TOOLS〔D37〕）。"""
    data = _load_yaml(CONFIG_DIR / "admission.yaml")
    _reject_unknown_keys(data, {"contract_version", "channels", "version"}, "admission.yaml")
    out = []
    for ch in data.get("channels", []):
        _reject_unknown_keys(ch, {"channel", "scope", "mode", "strength", "accepts"}, "admission.yaml")
        if ch["strength"] not in STRENGTHS:
            raise ContractError(f"admission.yaml: 非法 strength {ch['strength']}")
        out.append(ch)
    return out


def resolve_strength(channel: str) -> tuple[str, list[str]]:
    """admission 运行期判定：未登记渠道 fail-closed 为 not_admitted。"""
    for ch in load_admission():
        if ch["channel"] == channel:
            return ch["strength"], list(ch.get("accepts") or [])
    return "not_admitted", []


TOOL_EFFECT_SOURCES = ("code", "platform_mapped")
TOOL_QUEUE_CLASSES = ("interactive", "standard", "batch")
TOOL_TRUST_CLASSES = (
    "platform_curated", "business_record", "auto_derived", "tenant_authored",
    "external", "derived_record",  # derived_record：AI 派生层（ADR-046）的实现扩展值
)
TOOL_RESULT_PROVENANCE = ("single", "mixed")
_JSON_SCHEMA_TYPES = {"string", "integer", "number", "boolean", "object", "array"}
_TOOL_KINDS = {"read": "READ", "propose": "CONFIRM_WRITE", "auto": "AUTO_WRITE"}
_TOOL_RISKS = ("low", "medium", "high")
_LEGACY_NON_DOTTED = frozenset({"agent_list", "agent_wait", "agent_interrupt"})
# 空权限点只允许元工具（设计 §3；novacrm 既有元工具闭集）
_META_PERMISSION_TOOLS = frozenset({"skill.load", "skill.read_ref", "ask_user",
                                    "tool.search", "artifact.get"})
_TOOL_ID_RE = re.compile(r"^[a-z][a-zA-Z0-9_]*(\.[a-zA-Z0-9_]+)*$")
_PERM_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")
_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")


@lru_cache
def load_permission_registry() -> frozenset[str]:
    """权限点注册表：工具 required_permission 必须在此登记（§3 启动校验）。"""
    data = _load_yaml(CONFIG_DIR / "permissions.yaml")
    _reject_unknown_keys(data, {"contract_version", "permissions"}, "permissions.yaml")
    rows = data.get("permissions")
    if not isinstance(rows, list) or not rows or not all(isinstance(x, str) and x for x in rows):
        raise ContractError("permissions.yaml: permissions 必须是非空字符串列表")
    return frozenset(rows)


@lru_cache
def load_ui_cards() -> frozenset[str]:
    """前端已注册卡片类型注册表（ui.card 必须已注册）。"""
    data = _load_yaml(CONFIG_DIR / "ui_cards.yaml")
    _reject_unknown_keys(data, {"contract_version", "cards"}, "ui_cards.yaml")
    rows = data.get("cards")
    if not isinstance(rows, list) or not rows or not all(isinstance(x, str) and x for x in rows):
        raise ContractError("ui_cards.yaml: cards 必须是非空字符串列表")
    return frozenset(rows)


def _validate_tool_identity(tid: str, *,
                            kind: str | None = None, effect: str | None = None) -> None:
    if not isinstance(tid, str) or not _TOOL_ID_RE.match(tid):
        raise ContractError(f"tool_registry.yaml: 非法工具名 {tid!r}（小写点分/下划线命名）")
    name_part = tid.split(".")[-1]
    for prefix, allowed_kind in (("propose_", "propose"), ("auto_", "auto")):
        if name_part.startswith(prefix) and kind is not None and kind != allowed_kind:
            raise ContractError(
                f"tool_registry.yaml: {tid} 前缀 {prefix} 只能用于 kind={allowed_kind}")
    # 设计 §3：无点号的纯下划线工具名必须满足 kind 前缀；novacrm 存量点分/下划线名保留原 ID
    if "." not in tid and kind is not None and tid not in _LEGACY_NON_DOTTED:
        if kind == "propose" and not tid.startswith("propose_"):
            raise ContractError(f"tool_registry.yaml: {tid} kind=propose 必须以 propose_ 开头")
        if kind == "auto" and not tid.startswith("auto_"):
            raise ContractError(f"tool_registry.yaml: {tid} kind=auto 必须以 auto_ 开头")
        if kind == "read" and tid.startswith(("propose_", "auto_")):
            raise ContractError(f"tool_registry.yaml: {tid} kind=read 不得使用写前缀")
    if kind is not None:
        if kind not in _TOOL_KINDS:
            raise ContractError(f"tool_registry.yaml: {tid} 非法 kind {kind}（read|propose|auto）")
        if effect is not None and _TOOL_KINDS[kind] != effect:
            raise ContractError(
                f"tool_registry.yaml: {tid} kind={kind} 必须对应 effect={_TOOL_KINDS[kind]}（实际 {effect}）")


def _validate_tool_meta(t: dict, tid: str) -> None:
    kind = t.get("kind")
    risk = t.get("risk")
    _validate_tool_identity(tid, kind=kind, effect=t.get("effect"))
    if risk not in _TOOL_RISKS:
        raise ContractError(f"tool_registry.yaml: {tid} 非法 risk {risk}（low|medium|high）")
    if risk == "high" and kind == "auto":
        raise ContractError(f"tool_registry.yaml: {tid} risk=high 不得声明为 auto（自动写）")
    if risk == "high" and t["effect"] == "AUTO_WRITE":
        raise ContractError(f"tool_registry.yaml: {tid} risk=high 不得为 AUTO_WRITE")
    data_class = t.get("data_class")
    if isinstance(data_class, bool) or not isinstance(data_class, int) or not 1 <= data_class <= 3:
        raise ContractError(f"tool_registry.yaml: {tid} data_class 必填且必须是 1–3 整数（实际 {data_class!r}）")
    perm = t.get("required_permission")
    if not isinstance(perm, str):
        raise ContractError(f"tool_registry.yaml: {tid} required_permission 必须是字符串")
    if not perm:
        if tid not in _META_PERMISSION_TOOLS:
            raise ContractError(
                f"tool_registry.yaml: {tid} required_permission 为空只允许元工具 {sorted(_META_PERMISSION_TOOLS)}")
    elif not _PERM_RE.match(perm):
        raise ContractError(f"tool_registry.yaml: {tid} 非法权限点 {perm!r}")
    elif perm not in load_permission_registry():
        raise ContractError(f"tool_registry.yaml: {tid} 权限点 {perm!r} 未在权限注册表登记")
    cap = t.get("result_cap", 8192)
    if isinstance(cap, bool) or not isinstance(cap, int) or not 1 <= cap <= 52_428_800:
        raise ContractError(f"tool_registry.yaml: {tid} result_cap 必须是 1–52428800 的整数")
    target = t.get("target")
    version_field = t.get("version_field", "")
    if target is not None:
        if (not isinstance(target, (list, tuple)) or len(target) != 2
                or not all(isinstance(x, str) and x for x in target)
                or not _IDENT_RE.match(target[0])):
            raise ContractError(f"tool_registry.yaml: {tid} target 必须是 (对象类型, 入参ID字段名)")
    if not isinstance(version_field, str):
        raise ContractError(f"tool_registry.yaml: {tid} version_field 必须是字符串")
    if version_field and target is None:
        raise ContractError(f"tool_registry.yaml: {tid} version_field 声明了则必须同时声明 target")
    if target is not None or version_field:
        props = (t.get("args_schema") or {}).get("properties", {}) or {}
        if target is not None and target[1] not in props:
            raise ContractError(f"tool_registry.yaml: {tid} target 字段 {target[1]!r} 未在 args_schema 声明")
        if version_field and (not _IDENT_RE.match(version_field) or version_field not in props):
            raise ContractError(f"tool_registry.yaml: {tid} version_field {version_field!r} 未在 args_schema 声明")


def _validate_tool_entry(t: dict) -> None:
    """ToolSpec v2 运行期最小字段面校验（fail-closed；CI 与启动期同源）。"""
    tid = t.get("id") or "<missing-id>"
    for key in ("id", "description", "effect", "effect_source", "required_permission",
                "trust_class", "result_provenance", "timeout_ms", "queue_class",
                "max_result_bytes", "idempotency", "protected_fields", "args_schema",
                "result_schema", "audit", "kind", "risk", "data_class"):
        if key not in t:
            raise ContractError(f"tool_registry.yaml: {tid} 缺必填字段 {key}")
    if t["effect"] not in EFFECTS:
        raise ContractError(f"tool_registry.yaml: {tid} 非法 effect {t['effect']}")
    _validate_tool_meta(t, tid)
    if t["kind"] == "propose" and t["effect"] != "CONFIRM_WRITE":
        raise ContractError(f"tool_registry.yaml: {tid} kind=propose 必须 effect=CONFIRM_WRITE")
    if t["effect"] == "FORBIDDEN":
        raise ContractError(f"tool_registry.yaml: {tid} 注册表不得声明 FORBIDDEN（那是判定结论）")
    if t["effect_source"] not in TOOL_EFFECT_SOURCES:
        raise ContractError(f"tool_registry.yaml: {tid} 非法 effect_source {t['effect_source']}")
    if t["trust_class"] not in TOOL_TRUST_CLASSES:
        raise ContractError(f"tool_registry.yaml: {tid} 非法 trust_class {t['trust_class']}")
    if t["result_provenance"] not in TOOL_RESULT_PROVENANCE:
        raise ContractError(
            f"tool_registry.yaml: {tid} 非法 result_provenance {t['result_provenance']}")
    if t["queue_class"] not in TOOL_QUEUE_CLASSES:
        raise ContractError(f"tool_registry.yaml: {tid} 非法 queue_class {t['queue_class']}")
    if isinstance(t["timeout_ms"], bool) or not isinstance(t["timeout_ms"], int) or t["timeout_ms"] <= 0:
        raise ContractError(f"tool_registry.yaml: {tid} timeout_ms 必须是正整数")
    if isinstance(t["max_result_bytes"], bool) or not isinstance(t["max_result_bytes"], int) \
            or t["max_result_bytes"] <= 0:
        raise ContractError(f"tool_registry.yaml: {tid} max_result_bytes 必须是正整数")
    if not isinstance(t["protected_fields"], list) or not all(
            isinstance(x, str) and x for x in t["protected_fields"]):
        raise ContractError(f"tool_registry.yaml: {tid} protected_fields 必须是字符串列表")
    cap = t.get("max_effect_cap")
    if cap is not None and cap not in EFFECTS:
        raise ContractError(f"tool_registry.yaml: {tid} 非法 max_effect_cap {cap}")
    if cap is not None and EFFECT_ORDER[t["effect"]] > EFFECT_ORDER[cap]:
        raise ContractError(f"tool_registry.yaml: {tid} effect={t['effect']} 超过 max_effect_cap={cap}（只降不升）")

    # effect_policy（参数级 Effect 上调）尚未实现：非空即拒（禁止配置被静默忽略）
    if t.get("effect_policy") not in (None, {}, []):
        raise ContractError(f"tool_registry.yaml: {tid} effect_policy 非空但尚未实现（fail-closed）")

    # field_policies：READ 结果字段治理（D4）。支持 dict{field: policy} 或 list[{field, policy}]
    fp = t.get("field_policies") or {}
    if not isinstance(fp, (dict, list)):
        raise ContractError(f"tool_registry.yaml: {tid} field_policies 必须是对象或数组")
    policy_items = list(fp.items()) if isinstance(fp, dict) else [
        (x.get("field"), x.get("policy") or x.get("action")) for x in fp if isinstance(x, dict)]
    if isinstance(fp, list) and len(policy_items) != len(fp):
        raise ContractError(f"tool_registry.yaml: {tid} field_policies 数组项必须是对象")
    for field, policy in policy_items:
        if not isinstance(field, str) or not field:
            raise ContractError(f"tool_registry.yaml: {tid} field_policies 字段名必须是非空字符串")
        if str(policy) not in {"visible", "masked", "hidden", "aggregate_only"}:
            raise ContractError(
                f"tool_registry.yaml: {tid} field_policies[{field}] 非法策略 {policy}"
                "（visible/masked/hidden/aggregate_only）")

    # concurrency：运行期 Valkey 对象/租户锁；空 = 不加锁
    concurrency = t.get("concurrency")
    if concurrency not in (None, {}):
        if not isinstance(concurrency, dict):
            raise ContractError(f"tool_registry.yaml: {tid} concurrency 必须是对象")
        unknown = set(concurrency) - {"lock_scope", "wait_ms"}
        if unknown:
            raise ContractError(f"tool_registry.yaml: {tid} concurrency 未知键 {sorted(unknown)}")
        if concurrency.get("lock_scope") not in (None, "object", "tenant", "none"):
            raise ContractError(
                f"tool_registry.yaml: {tid} concurrency.lock_scope 必须是 object|tenant|none")
        wait_ms = concurrency.get("wait_ms", 2000)
        if not isinstance(wait_ms, int) or isinstance(wait_ms, bool) or not 0 <= wait_ms <= 5000:
            raise ContractError(f"tool_registry.yaml: {tid} concurrency.wait_ms 必须是 0–5000 整数")

    idem = t["idempotency"]
    if not isinstance(idem, dict):
        raise ContractError(f"tool_registry.yaml: {tid} idempotency 必须是对象")
    if t["effect"] in ("AUTO_WRITE", "CONFIRM_WRITE") and idem.get("key") != "run_id+tool+args_hash":
        raise ContractError(
            f"tool_registry.yaml: {tid} 写工具 idempotency.key 必须是 run_id+tool+args_hash（D35）")

    schema = t["args_schema"]
    if not isinstance(schema, dict):
        raise ContractError(f"tool_registry.yaml: {tid} args_schema 必须是对象")
    props = schema.get("properties", {})
    if not isinstance(props, dict):
        raise ContractError(f"tool_registry.yaml: {tid} args_schema.properties 必须是对象")
    required = schema.get("required", [])
    if not isinstance(required, list) or not all(isinstance(x, str) for x in required):
        raise ContractError(f"tool_registry.yaml: {tid} args_schema.required 必须是字符串列表")
    missing_props = [x for x in required if x not in props]
    if missing_props:
        raise ContractError(
            f"tool_registry.yaml: {tid} required 字段未在 properties 声明：{missing_props}")
    for forbidden_identity in ("tenant_id", "user_id"):
        if forbidden_identity in props:
            raise ContractError(
                f"tool_registry.yaml: {tid} 入参禁止身份字段 {forbidden_identity}（身份只来自上下文）")
    for name, prop in props.items():
        if not isinstance(prop, dict):
            raise ContractError(f"tool_registry.yaml: {tid} 参数 {name} 的 schema 必须是对象")
        declared_type = prop.get("type")
        types = declared_type if isinstance(declared_type, list) else [declared_type]
        unknown_types = [x for x in types if x is not None and x not in _JSON_SCHEMA_TYPES]
        if unknown_types:
            raise ContractError(f"tool_registry.yaml: {tid} 参数 {name} 非法 type {unknown_types}")
    for key in ("result_schema", "audit"):
        if not isinstance(t[key], dict):
            raise ContractError(f"tool_registry.yaml: {tid} {key} 必须是对象")

    # CC1 渐进披露/工具检索：一行摘要、deferred、检索提示词
    one_line = t.get("one_line", "")
    if not isinstance(one_line, str) or len(one_line) > 200:
        raise ContractError(f"tool_registry.yaml: {tid} one_line 必须是不超过 200 字的字符串")
    if not isinstance(t.get("deferred", False), bool):
        raise ContractError(f"tool_registry.yaml: {tid} deferred 必须是布尔值")
    hints = t.get("search_hints") or []
    if not isinstance(hints, list) or not all(isinstance(x, str) and x for x in hints):
        raise ContractError(f"tool_registry.yaml: {tid} search_hints 必须是字符串列表")

    # CC5 工具执行调度：只读工具才允许声明并发安全（写工具必须串行/独占）
    concurrency_safe = t.get("concurrency_safe", False)
    if not isinstance(concurrency_safe, bool):
        raise ContractError(f"tool_registry.yaml: {tid} concurrency_safe 必须是布尔值")
    parallel_safe = t.get("parallel_safe", False)
    if not isinstance(parallel_safe, bool):
        raise ContractError(f"tool_registry.yaml: {tid} parallel_safe 必须是布尔值")
    if (concurrency_safe or parallel_safe) and t["effect"] != "READ":
        raise ContractError(
            f"tool_registry.yaml: {tid} 非只读工具不得声明 concurrency_safe/parallel_safe=true（写必须独占）")

    # CC10 工具 UI 呈现契约：仅允许声明式元数据，禁止 HTML/脚本
    ui = t.get("ui") or {}
    if not isinstance(ui, dict):
        raise ContractError(f"tool_registry.yaml: {tid} ui 必须是对象")
    unknown_ui = set(ui) - {"title", "icon", "arg_summary", "result_preview", "danger", "card"}
    if unknown_ui:
        raise ContractError(f"tool_registry.yaml: {tid} ui 未知键 {sorted(unknown_ui)}")
    if "title" in ui and (not isinstance(ui["title"], str) or len(ui["title"]) > 60):
        raise ContractError(f"tool_registry.yaml: {tid} ui.title 必须是不超过 60 字的字符串")
    if "card" in ui and (not isinstance(ui["card"], str) or not ui["card"].strip()
                         or ui["card"] not in load_ui_cards()):
        raise ContractError(f"tool_registry.yaml: {tid} ui.card {ui.get('card')!r} 必须已在前端注册")
    if "arg_summary" in ui and (not isinstance(ui["arg_summary"], list)
                                or not all(isinstance(x, str) and x for x in ui["arg_summary"])):
        raise ContractError(f"tool_registry.yaml: {tid} ui.arg_summary 必须是字符串列表")
    if "arg_summary" in ui and (not isinstance(ui["arg_summary"], list)
                                or not all(isinstance(x, str) and x for x in ui["arg_summary"])):
        raise ContractError(f"tool_registry.yaml: {tid} ui.arg_summary 必须是字符串列表")
    preview_kinds = ("table", "text", "citations", "diff", "none")
    if "result_preview" in ui and ui["result_preview"] not in preview_kinds:
        raise ContractError(f"tool_registry.yaml: {tid} ui.result_preview 必须是 {'|'.join(preview_kinds)}")
    if "danger" in ui and not isinstance(ui["danger"], bool):
        raise ContractError(f"tool_registry.yaml: {tid} ui.danger 必须是布尔值")

    # 租户/场景 PRE checker 等：pre/post checker 必须已在 ai/tools/checkers.py 登记
    for field_name, getter in (("pre_checkers", "get_pre_checker"), ("post_checkers", "get_post_checker")):
        names = t.get(field_name) or []
        if not isinstance(names, list) or not all(isinstance(x, str) and x for x in names):
            raise ContractError(f"tool_registry.yaml: {tid} {field_name} 必须是字符串列表")
        if not names:
            continue
        import sys as _sys

        _server_root = str(Path(__file__).resolve().parent.parent)
        if _server_root not in _sys.path:
            _sys.path.insert(0, _server_root)
        from ai.tools import checkers as _checkers

        for name in names:
            if getattr(_checkers, getter)(name) is None:
                raise ContractError(
                    f"tool_registry.yaml: {tid} {field_name} 引用未登记 checker {name!r}"
                    "（须在 ai/tools/checkers.py 注册）")


def _skill_metadata_tool_refs() -> set[str]:
    """收集技能 frontmatter 的 metadata.tools（不触达 skill_loader，避免加载环）。"""
    out: set[str] = set()
    for path in sorted((CONFIG_DIR.parent / "skills").glob("**/SKILL.md")):
        m = re.match(r"^---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
        if not m:
            continue
        try:
            fm = yaml.safe_load(m.group(1))
        except yaml.YAMLError:
            continue
        meta = fm.get("metadata") if isinstance(fm, dict) else None
        tools = meta.get("tools") if isinstance(meta, dict) else None
        if isinstance(tools, list):
            out.update(x for x in tools if isinstance(x, str))
    return out


def _validate_propose_skill_coverage(entries: list[dict]) -> None:
    missing = sorted({e["id"] for e in entries if e.get("kind") == "propose"}
                     - _skill_metadata_tool_refs())
    if missing:
        raise ContractError(
            f"tool_registry.yaml: propose 工具未出现在任何技能 metadata.tools：{missing}")


def load_tool_registry() -> list[dict]:
    """C-01：ToolSpec v2 注册表。effect 必须在权威枚举内，且全字段运行期契约可校验。"""
    # 注意：本函数不做 lru_cache——配置错误必须在每次 CI/启动校验时暴露；
    # 运行期 ToolRegistry.load 自带 _loaded 缓存，热路径不重复解析 YAML。
    data = _load_yaml(CONFIG_DIR / "tool_registry.yaml")
    _reject_unknown_keys(data, {"contract_version", "tools"}, "tool_registry.yaml")
    allowed = {
        "id", "description", "effect", "effect_source", "effect_policy", "required_permission",
        "trust_class", "result_provenance", "max_effect_cap", "protected_fields", "field_policies",
        "idempotency", "concurrency", "timeout_ms", "queue_class", "max_result_bytes",
        "args_schema", "result_schema", "audit",
        "pre_checkers", "post_checkers",  # HM3 守卫管线：配置驱动 PRE/POST checker
        "one_line", "deferred", "search_hints", "concurrency_safe", "ui",  # CC1/CC5/CC10
        "kind", "risk", "data_class", "target", "version_field", "result_cap", "parallel_safe",
    }
    out = []
    seen: set[str] = set()
    for t in data.get("tools", []):
        _reject_unknown_keys(t, allowed, "tool_registry.yaml")
        tid = t.get("id")
        if tid in seen:
            raise ContractError(f"tool_registry.yaml: 重复工具 id {tid}（后者会静默覆盖前者）")
        seen.add(tid)
        _validate_tool_entry(t)
        out.append(t)
    _validate_propose_skill_coverage(out)
    return out


@lru_cache
def load_contracts_manifest() -> dict:
    """C-02/03/06/07/08 登记表。"""
    data = _load_yaml(CONFIG_DIR / "contracts.yaml")
    _reject_unknown_keys(data, {"contract_version", "contracts"}, "contracts.yaml")
    return data


def global_forbidden_version() -> int:
    return load_global_forbidden().contract_version


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
