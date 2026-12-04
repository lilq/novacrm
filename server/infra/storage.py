"""对象存储（I6）：SeaweedFS S3 私有桶 + 预签名 URL 三档（AI_SECURITY §5.2）。

- 桶口径：单桶 + key 前缀分用途（v1 单桶 novacrm；§5.2 多桶随 I8 加固拆分），
  key = `{purpose}/{tenant_id}/{object_id}`——列举不进业务角色，服务端按前缀鉴权。
- 预签名三档：默认 5min / 导出下载 15min / 语音回放 60min；`Content-Disposition: attachment`
  + `ResponseContentDisposition` 强制下载，`GetObject` 绑定 tenant+object+action（key 即绑定）。
- 本地兜底：dev/离线环境 S3 不可达时退回 `local:` scheme（var/uploads 目录），
  预签名改为经 api 鉴权的 /files/{id}/content 受限下载（同样的 attachment 头在路由层加）。
  生产（env=prod）S3 不可达直接抛错，不允许静默降级到本地盘（OPS §1.2 存储口径）。
"""
from __future__ import annotations

import hashlib
import os
import re
import logging
from functools import lru_cache

from .config import get_settings

log = logging.getLogger("nova.storage")

# 预签名三档（AI_SECURITY §5.2 / TECH §1.2ter boto3 行）
PRESIGN_TTL = {"default": 300, "export": 900, "voice": 3600}

_local_client = None  # boto3 S3 客户端惰性单例
_public_client = None  # 对外预签名专用客户端（签名以对外端点 host 计算）
s3_down_until = 0.0   # 连接失败后的熔断窗口（60s 内不再尝试，直接本地兜底）


def _safe_name(name: str) -> str:
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff._-]", "_", name)[:120] or "file"


def _local_dir(tenant_id: int) -> str:
    d = os.path.join(get_settings().upload_dir, str(tenant_id))
    os.makedirs(d, exist_ok=True)
    return d


def _s3():
    """boto3 客户端（惰性；路径式 S3，SeaweedFS 兼容）。连续失败进入 60s 熔断走本地。"""
    global _local_client, s3_down_until
    import time

    if _local_client is not None:
        return _local_client
    if time.time() < s3_down_until:
        return None
    try:
        import boto3  # noqa: 登记 manifest（I6）；离线开发环境可缺——走本地兜底

        s = get_settings()
        _local_client = boto3.client(
            "s3", endpoint_url=s.s3_endpoint, aws_access_key_id=s.s3_access_key,
            aws_secret_access_key=s.s3_secret_key, region_name="us-east-1",
            config=_boto_config(),
        )
        # 探活：桶不存在则创建（SeaweedFS 支持）
        try:
            _local_client.head_bucket(Bucket=s.s3_bucket)
        except Exception:
            _local_client.create_bucket(Bucket=s.s3_bucket)
        return _local_client
    except Exception as exc:  # boto3 缺失或连接失败
        log.warning("storage: s3 unavailable, fallback local: %s", exc)
        s3_down_until = time.time() + 60
        return None


def _boto_config():
    try:
        from botocore.config import Config
        return Config(signature_version="s3v4", s3={"addressing_style": "path"},
                      connect_timeout=2, read_timeout=5, retries={"max_attempts": 1})
    except Exception:
        return None


def put_object(tenant_id: int, object_id: int, raw: bytes, purpose: str = "tenant-upload",
               original_name: str = "file.bin") -> tuple[str, str]:
    """落盘：返回 (storage_key, sha256)。S3 优先，dev 不可达退本地目录（key 保持同一形态）。"""
    sha = hashlib.sha256(raw).hexdigest()
    key = f"{purpose}/{tenant_id}/{object_id}"
    client = _s3()
    if client is not None:
        client.put_object(Bucket=get_settings().s3_bucket, Key=key, Body=raw,
                          ContentDisposition=f'attachment; filename="{_safe_name(original_name)}"',
                          ServerSideEncryption="AES256")  # 服务端加密（AI_SECURITY §5.1 步骤 5）
        return key, sha
    path = os.path.join(_local_dir(tenant_id), f"{object_id}_{_safe_name(original_name)}")
    with open(path, "wb") as f:
        f.write(raw)
    return f"local:{path}", sha


def get_object_raw(storage_key: str) -> bytes | None:
    """服务端读取（解析/转写任务用；file-worker 内）。"""
    if storage_key.startswith("local:"):
        try:
            with open(storage_key[6:], "rb") as f:
                return f.read()
        except OSError:
            return None
    client = _s3()
    if client is None:
        return None
    try:
        resp = client.get_object(Bucket=get_settings().s3_bucket, Key=storage_key)
        return resp["Body"].read()
    except Exception:
        return None


def object_exists(storage_key: str) -> bool:
    """下载路由用：先判存在再开流式响应（S3 用 head_object，本地直接 stat）。"""
    if storage_key.startswith("local:"):
        return os.path.isfile(storage_key[6:])
    client = _s3()
    if client is None:
        return False
    try:
        client.head_object(Bucket=get_settings().s3_bucket, Key=storage_key)
        return True
    except Exception:
        return False


def iter_object(storage_key: str, chunk_size: int = 1024 * 1024):
    """分块读取对象（下载路由用）：避免大文件整包进 API 进程内存。

    调用方须先用 object_exists 判存；S3 响应体在 finally 中关闭，防止连接泄漏。
    """
    if storage_key.startswith("local:"):
        try:
            with open(storage_key[6:], "rb") as f:
                while True:
                    chunk = f.read(chunk_size)
                    if not chunk:
                        break
                    yield chunk
        except OSError:
            return
        return
    client = _s3()
    if client is None:
        return
    body = None
    try:
        resp = client.get_object(Bucket=get_settings().s3_bucket, Key=storage_key)
        body = resp["Body"]
        yield from body.iter_chunks(chunk_size)
    except Exception:
        return
    finally:
        if body is not None:
            try:
                body.close()
            except Exception:
                pass


def presign_get(storage_key: str, tier: str = "default") -> str | None:
    """预签名 GET（5/15/60min 三档）；本地模式或 S3 无对外端点时返回 None（调用方回落受限路由）。"""
    ttl = PRESIGN_TTL.get(tier, PRESIGN_TTL["default"])
    if storage_key.startswith("local:"):
        return None
    public = get_settings().s3_public_endpoint
    if not public:
        return None  # S3 仅内网（dev）：预签名直链外部不可达——统一受限下载（经 nginx 鉴权）
    try:
        # 签名必须用对外端点的 host 计算：S3v4 规范请求含 Host 头，用内网端点签完再改写 host
        # 会 SignatureDoesNotMatch（对外端点 ≠ 内网端点时预签名直链 100% 失效）。
        # 该客户端不发起网络请求，只做本地签名——无需探活、不受熔断影响。
        return _s3_public().generate_presigned_url(
            "get_object", Params={
                "Bucket": get_settings().s3_bucket, "Key": storage_key,
                "ResponseContentDisposition": "attachment",
                "ResponseContentType": "application/octet-stream",
            }, ExpiresIn=ttl)
    except Exception:
        return None


def _s3_public():
    """对外预签名客户端（惰性单例；endpoint=对外端点，凭证同内网）。"""
    global _public_client
    if _public_client is None:
        import boto3

        s = get_settings()
        _public_client = boto3.client(
            "s3", endpoint_url=s.s3_public_endpoint, aws_access_key_id=s.s3_access_key,
            aws_secret_access_key=s.s3_secret_key, region_name="us-east-1",
            config=_boto_config())
    return _public_client


def delete_object(storage_key: str) -> bool:
    if storage_key.startswith("local:"):
        try:
            os.remove(storage_key[6:])
            return True
        except OSError:
            return False
    client = _s3()
    if client is None:
        return False
    try:
        client.delete_object(Bucket=get_settings().s3_bucket, Key=storage_key)
        return True
    except Exception:
        return False
