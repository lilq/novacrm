-- 双角色拆分（TECH §2〔T3〕）：owner（novacrm_owner，POSTGRES_USER）承载迁移；
-- 应用角色 novacrm_app 非 owner、无 BYPASSRLS；I7 RLS 启用后运行时一律走 app 角色。
-- I0（RLS 未启用）：app 角色需要全量 DML 权限。
CREATE ROLE novacrm_app LOGIN PASSWORD 'novacrm_dev_pw' NOBYPASSRLS;

GRANT CONNECT ON DATABASE novacrm TO novacrm_app;
GRANT USAGE ON SCHEMA public TO novacrm_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO novacrm_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO novacrm_app;
-- 序列（雪花 ID 应用生成，但 Alembic autogenerate 等工具可能用）
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO novacrm_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO novacrm_app;
