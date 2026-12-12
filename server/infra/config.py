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
    jwt_secret_previous: str = ""      # 轮换重叠期：旧 key 只验签不签发，15min access 自然过渡
    jwt_access_ttl_min: int = 15       # SECURITY §3：access 15min
    jwt_refresh_ttl_day: int = 30      # refresh 30 天，一次性刷新 + 家族撤销

    # Web/API 基线（SECURITY §4.1）：精确 origin 白名单，逗号分隔；空 = 仅同源（不启用 CORS）。
    # 禁止 "*"：通配 origin 会让任意站点携带用户凭据发起跨域读写。
    allowed_origins: str = ""
    # 是否信任反向代理写入的 X-Real-IP / X-Forwarded-Proto（nginx 前置时开启；
    # API 端口若直接暴露公网则必须关闭，否则客户端可伪造来源 IP 绕过限流）
    trust_proxy: bool = False  # 只有经 nginx 前置时才可开启（compose 显式注入）；直连公网必须关闭
    # /metrics 抓取令牌（SECURITY §7.3 内部服务认证）：设置后 Prometheus 需携带 Bearer；
    # 生产未设置时该端点隐藏（404），避免匿名暴露实例指标与跨租户聚合快照。
    metrics_token: str = ""
    # step-up 窗口（SECURITY §3.2：敏感动作需近 5 分钟内的第二因子会话）
    step_up_window_sec: int = 300
    # 管理员 MFA 强制（SECURITY §3.1）：宽限期内未绑定只提示，到期后权限冻结（auth 路由除外）
    mfa_enforce_admin: bool = True
    mfa_grace_days: int = 30
    # 登录/注册限流（SECURITY §4.2；三维计数中的账号与 IP 两维在服务端强制执行）
    login_rate_per_min: int = 20
    login_ip_rate_per_min: int = 60
    register_ip_rate_per_min: int = 30   # 含 E2E 多租户场景；单邮箱另有 3/min 限流

    # Argon2id 参数（SECURITY §3〔N127〕：m=64MB, t=3, p=4）
    argon2_time_cost: int = 3
    argon2_memory_cost: int = 65536    # KiB = 64MB
    argon2_parallelism: int = 4

    # 敏感字段加密（TECH §2〔T11〕三列制）：32 字节 base64 主密钥，按租户 HKDF 派生
    field_encryption_key: str = ""
    blind_index_key: str = ""
    # 审计日锚点签名密钥（与数据加密/JWT 密钥域分离；未配置时回退字段密钥，见 §8.1）
    audit_anchor_key: str = ""
    # 日锚点异地/独立存储副本目录（§8.1：锚点在独立存储 + 异地；配置后每次封段写第二份）
    audit_anchor_mirror_dir: str = ""

    log_level: str = "INFO"
    timezone: str = "Asia/Shanghai"

    # 对外站点地址（密码重置链接等）
    app_public_url: str = "http://localhost"
    # SMTP 发送通道（未配置时生产只记录「已请求」不落令牌；开发写 warning 便于联调）
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "no-reply@novacrm.local"
    smtp_starttls: bool = True

    # 外部渠道分发（P2-5）：周用量摘要 / 配额预警外推到 webhook/飞书/Telegram。
    # distrib_enabled 总开关默认关——生产启用需先在 deploy/egress/smokescreen.acl.yaml
    # 登记目标域名（GATE-3 发布事件），再显式开启；渠道未配置 = 自动跳过。
    distrib_enabled: bool = False
    distrib_webhook_url: str = ""        # 通用 webhook（POST JSON；可选 HMAC 签名）
    distrib_webhook_secret: str = ""     # HMAC-SHA256 签名密钥（空 = 不签名）
    distrib_feishu_webhook: str = ""     # 飞书自定义机器人 incoming webhook
    distrib_telegram_bot_token: str = "" # Telegram Bot API token（与 chat_id 成对生效）
    distrib_telegram_chat_id: str = ""

    # 对外只读 MCP Server（P2-4；TOOLS §12 最小只读子集——kb_search/kb_get/kb_stats）。
    # 默认关：开启 = 对外暴露新攻击面，须先评估 nginx 暴露面与 OPS §1.2 服务清单登记
    mcp_server_enabled: bool = False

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
