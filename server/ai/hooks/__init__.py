"""CC13 生命周期 Hook 包：平台注册函数 + 租户启用配置（无代码执行面）。"""
from ai.hooks.registry import (HOOK_EVENTS, HookConfigError, HookResult, HookSpec,
                               load_hook_specs, register_hook, registered_hooks, reset_config_cache,
                               run_hooks)

__all__ = ["HOOK_EVENTS", "HookConfigError", "HookResult", "HookSpec", "load_hook_specs",
           "register_hook", "registered_hooks", "reset_config_cache", "run_hooks"]
