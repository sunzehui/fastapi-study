from functools import lru_cache
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, ScoredPoint, VectorParams

from ..core.config import config
from .embedding import EMBED_DIM


@lru_cache(maxsize=1)
def get_client() -> QdrantClient:
    """嵌入式 Qdrant（无服务端），数据落盘到 config.rag_qdrant_path。

    本地模式同一路径同一时间只允许一个进程打开。
    """
    path = Path(config.rag_qdrant_path)
    path.mkdir(parents=True, exist_ok=True)
    return QdrantClient(path=str(path))


def ensure_collection(client: QdrantClient | None = None) -> None:
    client = client or get_client()
    if not client.collection_exists(config.rag_collection):
        client.create_collection(
            collection_name=config.rag_collection,
            vectors_config=VectorParams(size=EMBED_DIM, distance=Distance.COSINE),
        )


def upsert(points: list[PointStruct], *, client: QdrantClient | None = None) -> None:
    client = client or get_client()
    ensure_collection(client)
    client.upsert(collection_name=config.rag_collection, points=points)


def search(
    vector: list[float],
    *,
    limit: int | None = None,
    client: QdrantClient | None = None,
) -> list[ScoredPoint]:
    client = client or get_client()
    result = client.query_points(
        collection_name=config.rag_collection,
        query=vector,
        limit=limit or config.rag_top_k,
        with_payload=True,
    )
    return result.points
