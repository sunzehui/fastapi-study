from functools import lru_cache

from fastembed import TextEmbedding

from ..core.config import config

EMBED_DIM = 512


@lru_cache(maxsize=1)
def get_embedder() -> TextEmbedding:
    """懒加载本地 embedding 模型；首次调用会下载模型文件。"""
    return TextEmbedding(model_name=config.rag_embed_model)


def embed_texts(texts: list[str]) -> list[list[float]]:
    return [vector.tolist() for vector in get_embedder().embed(texts)]


def embed_query(text: str) -> list[float]:
    return embed_texts([text])[0]
