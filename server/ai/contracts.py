"""契约冻结加载与校验（GATE-0；BUILD_CONTRACTS §1，ADR-023）。

- 8 项契约以 YAML + 代码 schema 定死字段名与语义；未知键报错（fail-closed）
- contract_version 变更必须有递增与兼容说明（TECH §1.4 判据；CI 断言见 scripts/check_contracts.py）
"""

from __future__ import annotations

import json
import os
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
    _reject_unknown_keys(
        data,
        {"contract_version", "ops", "forbid_effects", "config_overridable"},
        "global_forbidden.yaml",
    )
    if not data["ops"]:
        raise ContractError("global_forbidden.yaml: ops 不可为空（G0-3 要求 10 项）")
    return GlobalForbidden(
        contract_version=int(data["contract_version"]),
        ops=list(data["ops"]),
        forbid_effects=list(data.get("forbid_effects", ["AUTO_WRITE", "CONFIRM_WRITE"])),
        config_overridable=bool(data.get("config_overridable", False)),
    )


@lru_cache
def load_endpoints() -> list[dict]:
    """G0-6：模型端点登记表。请求未登记 endpoint_id 即拒；kind=dev 不进路由与 fallback。

    生产配置 = model_endpoints.yaml（禁 kind=dev，〔O72〕发布扫描对象）；
    NOVA_ENV != prod 时合并 model_endpoints.dev.yaml（开发档，ADR-011：dev 结果只作 smoke 级）。
    """
    data = _load_yaml(CONFIG_DIR / "model_endpoints.yaml")
    _reject_unknown_keys(data, {"contract_version", "endpoints"}, "model_endpoints.yaml")
    allowed = {
        "endpoint_id", "kind", "provider", "ctx_window", "out_max", "capabilities",
        "serving", "data_policy_fit", "status", "weight_revision", "sha256", "max_concurrency",
        "model", "base_url",  # 开发档：GGUF 权重路径 / OpenAI 兼容 base_url（I8 落 ai_model_endpoint 表）
        "api_key_env",  # 多云端点：各端点独立密钥环境变量名（缺省回退 NOVA_LLM_CLOUD_KEY/LOCAL_KEY）
        # A-04〔AI78〕能力面：streaming/structured_json/tool_calling/first_token_p95_ms/
        # data_class_max/tier/byok——capabilities 消费者（路由解析）落地后不再是死字段
        "streaming", "structured_json", "tool_calling", "first_token_p95_ms",
        "data_class_max", "tier", "byok",
        # W2.5：思考开关/模板覆盖按端点声明，去全局硬编码
        "enable_thinking", "chat_template",
    }
    out = []
    for ep in data.get("endpoints", []):
        _reject_unknown_keys(ep, allowed, "model_endpoints.yaml")
        if not ep.get("endpoint_id"):
            raise ContractError("model_endpoints.yaml: endpoint_id 必填")
        if ep.get("ctx_window") is None:  # NOT NULL（C-04）
            raise ContractError(f"model_endpoints.yaml: {ep['endpoint_id']} ctx_window NOT NULL")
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
                if not ep.get("endpoint_id") or ep.get("ctx_window") is None:
                    raise ContractError("model_endpoints.dev.yaml: endpoint_id / ctx_window 必填")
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
    allowed = {"channel", "scope", "mode", "strength", "accepts"}
    out = []
    for ch in data.get("channels", []):
        _reject_unknown_keys(ch, allowed, "admission.yaml channel")
        if ch["strength"] not in STRENGTHS:
            raise ContractError(f"admission.yaml: 非法 strength {ch['strength']}")
        out.append(ch)
    return out


def resolve_strength(channel: str) -> tuple[str, list[str]]:
    """B-W01 admission 运行期判定（TOOLS 判定第五元〔D37〕——「这句话算不算一次请求」）。

    返回 (strength, accepts)。fail-closed：渠道不在表内 → ("not_admitted", [])——
    未登记渠道不因「没写」而放行（机器人/CI/系统代理若能直接产副作用，群聊 @ 就是绕 Plan 的通道）。
    """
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


def _validate_tool_entry(t: dict) -> None:
    """ToolSpec v2 运行期最小字段面校验（fail-closed；CI 与启动期同源）。"""
    tid = t.get("id") or "<missing-id>"
    for key in ("id", "description", "effect", "effect_source", "required_permission",
                "trust_class", "result_provenance", "timeout_ms", "queue_class",
                "max_result_bytes", "idempotency", "protected_fields", "args_schema",
                "result_schema", "audit"):
        if key not in t:
            raise ContractError(f"tool_registry.yaml: {tid} 缺必填字段 {key}")
    if t["effect"] not in EFFECTS:
        raise ContractError(f"tool_registry.yaml: {tid} 非法 effect {t['effect']}")
    if t["effect_source"] not in TOOL_EFFECT_SOURCES:
        raise ContractError(f"tool_registry.yaml: {tid} 非法 effect_source {t['effect_source']}")
    if t["trust_class"] not in TOOL_TRUST_CLASSES:
        raise ContractError(f"tool_registry.yaml: {tid} 非法 trust_class {t['trust_class']}")
    if t["result_provenance"] not in TOOL_RESULT_PROVENANCE:
        raise ContractError(
            f"tool_registry.yaml: {tid} 非法 result_provenance {t['result_provenance']}")
    if t["queue_class"] not in TOOL_QUEUE_CLASSES:
        raise ContractError(f"tool_registry.yaml: {tid} 非法 queue_class {t['queue_class']}")
    if not isinstance(t["timeout_ms"], int) or isinstance(t["timeout_ms"], bool) or t["timeout_ms"] <= 0:
        raise ContractError(f"tool_registry.yaml: {tid} timeout_ms 必须是正整数")
    if not isinstance(t["max_result_bytes"], int) or isinstance(t["max_result_bytes"], bool) \
            or t["max_result_bytes"] <= 0:
        raise ContractError(f"tool_registry.yaml: {tid} max_result_bytes 必须是正整数")
    if not isinstance(t["protected_fields"], list) or not all(
            isinstance(x, str) and x for x in t["protected_fields"]):
        raise ContractError(f"tool_registry.yaml: {tid} protected_fields 必须是字符串列表")

    cap = t.get("max_effect_cap")
    if cap is not None and cap not in EFFECTS:
        raise ContractError(f"tool_registry.yaml: {tid} 非法 max_effect_cap {cap}")
    if cap is not None and EFFECT_ORDER[t["effect"]] > EFFECT_ORDER[cap]:
        raise ContractError(
            f"tool_registry.yaml: {tid} effect={t['effect']} 超过 max_effect_cap={cap}（只降不升）")

    # effect_policy（参数级 Effect 上调）尚未实现：非空即拒，避免「配置写了但被静默忽略」的假治理
    if t.get("effect_policy") not in (None, {}, []):
        raise ContractError(
            f"tool_registry.yaml: {tid} effect_policy 非空，但运行期参数级 Effect 规则尚未实现"
            "（fail-closed：先实现再启用，禁止静默忽略）")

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
    for name, prop in props.items():
        if not isinstance(prop, dict):
            raise ContractError(f"tool_registry.yaml: {tid} 参数 {name} 的 schema 必须是对象")
        declared_type = prop.get("type")
        types = declared_type if isinstance(declared_type, list) else [declared_type]
        unknown_types = [x for x in types if x is not None and x not in _JSON_SCHEMA_TYPES]
        if unknown_types:
            raise ContractError(f"tool_registry.yaml: {tid} 参数 {name} 非法 type {unknown_types}")
    if not isinstance(t["result_schema"], dict):
        raise ContractError(f"tool_registry.yaml: {tid} result_schema 必须是对象")
    if not isinstance(t["audit"], dict):
        raise ContractError(f"tool_registry.yaml: {tid} audit 必须是对象")

    # CC1 渐进披露/工具检索：一行摘要、deferred、检索提示词
    one_line = t.get("one_line", "")
    if not isinstance(one_line, str) or len(one_line) > 200:
        raise ContractError(f"tool_registry.yaml: {tid} one_line 必须是不超过 200 字的字符串")
    deferred = t.get("deferred", False)
    if not isinstance(deferred, bool):
        raise ContractError(f"tool_registry.yaml: {tid} deferred 必须是布尔值")
    hints = t.get("search_hints") or []
    if not isinstance(hints, list) or not all(isinstance(x, str) and x for x in hints):
        raise ContractError(f"tool_registry.yaml: {tid} search_hints 必须是字符串列表")

    # CC5 工具执行调度：只读工具才允许声明并发安全（写工具必须串行/独占）
    concurrency_safe = t.get("concurrency_safe", False)
    if not isinstance(concurrency_safe, bool):
        raise ContractError(f"tool_registry.yaml: {tid} concurrency_safe 必须是布尔值")
    if concurrency_safe and t["effect"] in ("AUTO_WRITE", "CONFIRM_WRITE"):
        raise ContractError(
            f"tool_registry.yaml: {tid} 写工具不得声明 concurrency_safe=true（写必须独占）")

    # CC10 工具 UI 呈现契约：仅允许声明式元数据，禁止 HTML/脚本
    ui = t.get("ui") or {}
    if not isinstance(ui, dict):
        raise ContractError(f"tool_registry.yaml: {tid} ui 必须是对象")
    unknown_ui = set(ui) - {"title", "icon", "arg_summary", "result_preview", "danger"}
    if unknown_ui:
        raise ContractError(f"tool_registry.yaml: {tid} ui 未知键 {sorted(unknown_ui)}")
    if "title" in ui and (not isinstance(ui["title"], str) or len(ui["title"]) > 60):
        raise ContractError(f"tool_registry.yaml: {tid} ui.title 必须是不超过 60 字的字符串")
    if "arg_summary" in ui and (not isinstance(ui["arg_summary"], list)
                                or not all(isinstance(x, str) and x for x in ui["arg_summary"])):
        raise ContractError(f"tool_registry.yaml: {tid} ui.arg_summary 必须是字符串列表")
    if "result_preview" in ui and ui["result_preview"] not in (
            "table", "text", "citations", "diff", "none"):
        raise ContractError(
            f"tool_registry.yaml: {tid} ui.result_preview 必须是 table|text|citations|diff|none")
    if "danger" in ui and not isinstance(ui["danger"], bool):
        raise ContractError(f"tool_registry.yaml: {tid} ui.danger 必须是布尔值")

    # HM3 守卫管线：pre/post checker 必须已在 ai/tools/checkers.py 登记（fail-closed：
    # 配置引用未注册 checker = 启动即拒，不允许「写了但运行期被静默忽略」）
    for field_name, getter in (("pre_checkers", "get_pre_checker"),
                               ("post_checkers", "get_post_checker")):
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
