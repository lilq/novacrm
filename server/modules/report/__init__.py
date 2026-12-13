"""洞察报告制品域（AI_INSIGHT_GOVERNANCE_DESIGN §4.1）。

模块边界：本域只做确定性报告制品/版本/渲染/发布台账，不 import `ai/`；
LLM 叙事由组装层（worker/api）调用 `ai/skill_registry` + `infra/model_call` 后传入。
"""

from .models import AiFactBundle, AiReport, AiReportPublishAttempt, AiReportRevision

__all__ = ["AiFactBundle", "AiReport", "AiReportRevision", "AiReportPublishAttempt"]
