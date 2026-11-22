"""Tool Registry（I4，C-01 ToolSpec v2 执行载体）。

ai/ 不 import modules/（check_architecture G0-2 边界）：业务 handler 由 api 组装层
（api/tool_handlers.py）启动时注入本注册表，见 BUILD_ARCHITECTURE §4「AI 只能经 Tool 接口反向调 modules」。
"""
