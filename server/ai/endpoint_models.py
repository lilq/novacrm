"""ai_model_endpoint ORM（P52 表化；ADR-023——YAML 为机检权威，本表为登记快照，
由 seed_endpoints.py 幂等同步、check_endpoint_sync.py 锁定一致）。"""

from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Index, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import Base


class AiModelEndpoint(Base):
    """模型能力注册表（TECH §6；GATE-0 G0-6）。平台资产：无 tenant_id、不进 RLS（同 ai_mcp_server）。"""

    __tablename__ = "ai_model_endpoint"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    endpoint_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)  # prod | dev
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ctx_window: Mapped[int] = mapped_column(BigInteger, nullable=False)
    out_max: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    capabilities: Mapped[list] = mapped_column(JSON, nullable=False, server_default=text("'[]'::json"))
    serving: Mapped[str] = mapped_column(String(32), nullable=False)
    data_policy_fit: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="candidate")
    max_concurrency: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    first_token_p95_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    data_class_max: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    streaming: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    structured_json: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    tool_calling: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    tier: Mapped[str | None] = mapped_column(String(16), nullable=True)
    byok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    weight_revision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    base_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    evidence_tier: Mapped[str | None] = mapped_column(String(16), nullable=True)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    gmt_modify_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


__all__ = ["AiModelEndpoint"]
