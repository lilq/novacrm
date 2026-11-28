"""P51 完整版：MFA（TOTP，密钥三列制加密）+ 隐私同意记录（append-only 事件流）。

- MFA：sys_user 加 totp_secret_cipher（AES-GCM，TECH 〔T11〕三列制——secret 本身就是凭据，禁明文）、
  totp_enabled。设计出处 PRD §5.0.2〔R82〕MFA 前置、v2.2 §「I8 待落 MFA」。
- 同意记录：sys_consent append-only（grant/revoke 事件流水，〔R63〕隐私与同意「逐项状态查看
  与撤回、留痕导出」）；轨迹/OCR/语音/通讯录逐项。用户级资源（跨租户），策略对齐
  sys_membership 的「自身可见」（user_id = app.user_id）。

Revision ID: k4b9f6d2e8c1
Revises: j2a7c4e9b5d1
"""
from alembic import op
import sqlalchemy as sa

revision = "k4b9f6d2e8c1"
down_revision = "j2a7c4e9b5d1"
branch_labels = None
depends_on = None

_CTX = "current_setting('app.user_id', true)::bigint"


def upgrade() -> None:
    op.add_column("sys_user", sa.Column("totp_secret_cipher", sa.LargeBinary(), nullable=True))
    op.add_column("sys_user", sa.Column("totp_enabled", sa.SmallInteger(), nullable=False, server_default="0"))

    op.create_table(
        "sys_consent",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False, index=True),
        sa.Column("consent_type", sa.String(32), nullable=False),  # track|ocr|asr|contacts|privacy_policy
        sa.Column("action", sa.String(16), nullable=False),         # grant|revoke
        sa.Column("version", sa.String(32), nullable=False, server_default="v1"),
        sa.Column("note", sa.String(255), nullable=True),
        sa.Column("gmt_create_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_sys_consent_user", "sys_consent", ["user_id", "consent_type"])
    # RLS：用户级资源（与 sys_membership「自身可见」同策略——user_id = app.user_id）
    op.execute("ALTER TABLE sys_consent ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sys_consent FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY consent_owner ON sys_consent "
        f"USING (user_id = {_CTX}) WITH CHECK (user_id = {_CTX})")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS consent_owner ON sys_consent")
    op.execute("ALTER TABLE sys_consent NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sys_consent DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_sys_consent_user", table_name="sys_consent")
    op.drop_table("sys_consent")
    op.drop_column("sys_user", "totp_enabled")
    op.drop_column("sys_user", "totp_secret_cipher")
