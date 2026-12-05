"""全局配置（pydantic-settings，12-factor：全部来自环境变量）。"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NOVA_", env_file=".env", extra="ignore")

    env: str = "dev"  # dev / staging / prod
    role: str = "api"  # api / worker / scheduler

    # 平台运营白名单（W3 Skill 状态机/发布）：逗号分隔 user_id。
    # 不引入 platform_admin 租户角色——避免租户管理员通过 /org/members 自授跨租户权限。
    platform_admin_ids: str = ""

    database_url: str = "postgresql+psycopg://novacrm_app:novacrm_dev_pw@localhost:5432/novacrm"
    migration_url: str = ""  # B-W04 对账作业的 owner 通道（NOVA_MIGRATION_URL；空则退 database_url）
    # 连接池预算（2026-12 容量修复）：单进程 pool_size+max_overflow 必须纳入多进程总预算，
    # 否则 api + 三档 worker + file-worker + scheduler 叠加可超过 PostgreSQL max_connections。
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_pool_timeout: float = 5.0       # 拿不到连接快速失败（默认 30s 会让请求堆积）
    db_pool_recycle: int = 1800
    db_statement_timeout_ms: int = 5000          # 普通业务 SQL 上限（NL2SQL 仍更严格 5s）
    db_idle_in_transaction_timeout_ms: int = 120000  # 兜底回收泄漏事务，不与 LLM 120s 超时冲突
    valkey_url: str = "redis://localhost:6379/0"
    s3_endpoint: str = "http://localhost:8333"
    s3_access_key: str = "nova"
    s3_secret_key: str = "nova_secret"
    s3_bucket: str = "novacrm"
    # 对外预签名端点（AI_SECURITY §5.2）：空 = S3 仅内网，预签名回落受限下载路由（/files/{id}/content）
    s3_public_endpoint: str = ""

    jwt_secret: str = "dev-only-change-me"
    jwt_access_ttl_min: int = 15       # SECURITY §3：access 15min
    jwt_refresh_ttl_day: int = 30      # refresh 30 天，一次性刷新 + 家族撤销

    # Argon2id 参数（SECURITY §3〔N127〕：m=64MB, t=3, p=4）
    argon2_time_cost: int = 3
    argon2_memory_cost: int = 65536    # KiB = 64MB
    argon2_parallelism: int = 4

    # 敏感字段加密（TECH §2〔T11〕三列制）：32 字节 base64 主密钥，按租户 HKDF 派生
    field_encryption_key: str = ""
    blind_index_key: str = ""

    log_level: str = "INFO"
    timezone: str = "Asia/Shanghai"

    # 登录失败锁定（SECURITY §3：5 次失败锁 15min，退避 15m/1h/6h）
    login_max_failures: int = 5
    login_lock_base_min: int = 15

    # 限流（SECURITY §4.2：写 API 60/min 令牌桶，Valkey）
    write_rate_per_min: int = 60

    # 上传原文本地落盘（ADR-032：v1 本地目录；SeaweedFS 预签名随后续批次）
    upload_dir: str = "var/uploads"
    # 工具大结果落盘（>50k 字符，TOOLS §8.3 / AI_DESIGN §9-5；I4）
    large_results_dir: str = "var/large_results"


@lru_cache
def get_settings() -> Settings:
    return Settings()
