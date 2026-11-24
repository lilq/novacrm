"""记忆键注册表装载与 lint（AI_MEMORY_DESIGN §5）——实现在 infra/memory_registry.py（模块层与 AI 层共用），
此处再导出以保持 `ai.memory.lint` 的权威命名。"""
from infra.memory_registry import ContractError, KEYS_FILE, SCOPES, key_spec, lint_key, load_keys, max_cardinality

__all__ = ["ContractError", "KEYS_FILE", "SCOPES", "key_spec", "lint_key", "load_keys", "max_cardinality"]
