"""嵌入向量提供方（I3 知识库；AI_KB_DESIGN §4.2 / 〔K33〕）。

- 开发档载体：本地 Qwen3-Embedding-0.6B（1024 维，与 TECH 定案 bge-m3 同维度规格）。
  双载体（2026-12-09 选型方案 §7.4-3）：
    - NOVA_EMBED_URL 配置 → llama-server HTTP 档（Q8_0 GGUF，pooling=last；调用方 L2 归一化）
    - 未配置 → sentence-transformers 进程内档（对照基准；模型不出域，TECH 数据边界）
  两路径均不加查询 instruct 前缀（与现行 encode() 行为一致——一致性校验余弦 ≈1 后切换）。
- embed_profile 强一致（〔K33〕）：入库与检索按同一 profile 过滤，跨 profile 命中丢弃；
  载体更换须新增 profile 并做影子双写，不得混用同一索引（全新库换 profile 名即零成本切换）。
- 模型懒加载单例（首次调用加载约 1s，CPU 单条编码 ~0.5s）。
"""

from __future__ import annotations

import math
import os
import threading

from infra.config import get_settings
from infra.log import get_logger

log = get_logger("embedding")

# HTTP 载体（llama-server --embeddings --pooling last；compose/宿主经 NOVA_EMBED_URL 注入）
EMBED_HTTP_URL = os.environ.get("NOVA_EMBED_URL", "").rstrip("/")
# 开发档 profile：载体变更即换名（〔K33〕不得混用同一索引；选型方案 §7.4-3）
EMBED_PROFILE = "dev_qwen3_e0.6b_llamacpp_1024" if EMBED_HTTP_URL else "dev_qwen3_emb_0.6b_1024"
EMBED_DIM = 1024
# 容器内挂载（compose: /home/lileiqiang/models:/models:ro）；开发机直跑时用 WSL 原路径
MODEL_PATH = os.environ.get("NOVA_EMBED_MODEL_PATH", "/models/Qwen/Qwen3-Embedding-0.6B")
EMBED_HTTP_MODEL = os.environ.get("NOVA_EMBED_HTTP_MODEL", "qwen3-embedding-0.6b")

_model = None
_lock = threading.Lock()


class EmbeddingUnavailable(RuntimeError):
    """嵌入载体不可用（模型缺失/加载失败/HTTP 不可达）——检索向量路降级、入库拒绝静默。"""


def _load():
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                try:
                    from sentence_transformers import SentenceTransformer

                    _model = SentenceTransformer(MODEL_PATH, device="cpu")
                    log.info("embedding model loaded", profile=EMBED_PROFILE, dim=EMBED_DIM)
                except Exception as exc:  # 模型缺失等 → 明确不可用，不做静默降级
                    raise EmbeddingUnavailable(f"嵌入模型不可用（{MODEL_PATH}）：{exc}") from exc
    return _model


def _embed_http(texts: list[str]) -> list[list[float]]:
    """llama-server /v1/embeddings（pooling=last）：L2 归一化对齐 sentence-transformers 路径
    （归一化向量，余弦=内积；normalize 后两路径同文本余弦 ≈1，一致性校验见选型方案 §7.4-3）。"""
    import httpx

    try:
        resp = httpx.post(
            f"{EMBED_HTTP_URL}/v1/embeddings",
            json={"model": EMBED_HTTP_MODEL, "input": texts},
            timeout=60.0,
            trust_env=False,  # 本地内网档不出域——宿主 shell 的 http_proxy 通配 no_proxy 格式 httpx 不识别，显式绕开
        )
        resp.raise_for_status()
    except Exception as exc:
        raise EmbeddingUnavailable(f"嵌入 HTTP 载体不可用（{EMBED_HTTP_URL}）：{exc}") from exc
    out: list[list[float]] = []
    for item in resp.json().get("data", []):
        vec = [float(x) for x in item["embedding"]]
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        out.append([x / norm for x in vec])
    if len(out) != len(texts):
        raise EmbeddingUnavailable(f"嵌入 HTTP 载体返回条数不符（{len(out)} != {len(texts)}）")
    return out


def embed_profile() -> str:
    """当前生效的嵌入档案（入库与检索同源校验，〔K33〕）。"""
    return EMBED_PROFILE


def embed_texts(texts: list[str]) -> list[list[float]]:
    """批量编码（入库/查询共用；归一化向量，余弦=内积）。"""
    if EMBED_HTTP_URL:
        return _embed_http(texts)
    model = _load()
    vecs = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
    return [list(map(float, v)) for v in vecs]


def embed_query(query: str) -> list[float]:
    return embed_texts([query])[0]


def warmup() -> bool:
    """启动预热（api lifespan 后台线程加载）：进程内档冷加载 ~4s 且是同步 torch 推理——
    留在首个检索请求内会阻塞 event loop、吃掉整个首字预算（〔R55〕≤3s 实测 5.17s 的主因）。
    返回是否可用（失败只告警——检索按 is_available 降级，不影响启动）。"""
    try:
        if EMBED_HTTP_URL:
            import httpx

            httpx.get(f"{EMBED_HTTP_URL}/health", timeout=5.0, trust_env=False).raise_for_status()
            log.info("embedding http warmup ok", url=EMBED_HTTP_URL, profile=EMBED_PROFILE)
            return True
        _load()
        return True
    except Exception as exc:
        log.awarning("embedding warmup failed——检索将走 keyword-only", error=str(exc))
        return False


def is_available() -> bool:
    """载体是否可用（检索降级判定；不触发加载）。"""
    if EMBED_HTTP_URL:
        return bool(get_settings())
    return os.path.isdir(MODEL_PATH) and bool(get_settings())
