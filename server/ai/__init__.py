"""AI 内核（TECH §1.3）：I0 只承载治理原语——契约冻结、Policy Kernel 最小集、止血开关。

模块边界（BUILD_ARCHITECTURE §4，check_architecture.py AST 机检）：
- ai/ 只经 Tool 接口调 modules，不 import modules/*
- 业务代码不直连 litellm/langfuse SDK
"""
