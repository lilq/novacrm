"""嵌入向量提供方（I3 知识库；AI_KB_DESIGN §4.2 / 〔K33〕）。

- 开发档载体：本地 Qwen3-Embedding-0.6B（1024 维，与 TECH 定案 bge-m3 同维度规格），
  sentence-transformers 进程内加载，模型不出域（TECH 数据边界）。
- embed_profile 强一致（〔K33〕）：入库与检索按同一 profile 过滤，跨 profile 命中丢弃；
  载体更换（TEI@bge-m3 / 云 API）须新增 profile 并做影子双写，不得混用同一索引。
- 模型懒加载单例（首次调用加载约 1s，CPU 单条编码 ~0.5s）。
"""

from __future__ import annotations

import os
import threading

from infra.config import get_settings
from infra.log import get_logger

log = get_logger("embedding")

# 开发档 profile（TEI@bge-m3 生产档上线后新增 profile 并影子双写，不得混用）
EMBED_PROFILE = "dev_qwen3_emb_0.6b_1024"
EMBED_DIM = 1024
# 容器内挂载（compose: /home/lileiqiang/models:/models:ro）；开发机直跑时用 WSL 原路径
MODEL_PATH = os.environ.get("NOVA_EMBED_MODEL_PATH", "/models/Qwen/Qwen3-Embedding-0.6B")

_model = None
_lock = threading.Lock()


class EmbeddingUnavailable(RuntimeError):
    """嵌入载体不可用（模型缺失/加载失败）——检索向量路降级、入库拒绝静默。"""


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


def embed_profile() -> str:
    """当前生效的嵌入档案（入库与检索同源校验，〔K33〕）。"""
    return EMBED_PROFILE


def embed_texts(texts: list[str]) -> list[list[float]]:
    """批量编码（入库/查询共用；归一化向量，余弦=内积）。"""
    model = _load()
    vecs = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
    return [list(map(float, v)) for v in vecs]


def embed_query(query: str) -> list[float]:
    return embed_texts([query])[0]


def is_available() -> bool:
    """载体是否可用（检索降级判定；不触发加载）。"""
    import os

    return os.path.isdir(MODEL_PATH) and bool(get_settings())
