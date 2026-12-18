from functools import lru_cache
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    Filter,
    PointIdsList,
    PointStruct,
    Record,
    ScoredPoint,
    VectorParams,
)

from ..core.config import config
from .embedding import EMBED_DIM


def _name(collection: str | None) -> str:
    return collection or config.rag_collection


@lru_cache(maxsize=1)
def get_client() -> QdrantClient:
    """嵌入式 Qdrant（无服务端），数据落盘到 config.rag_qdrant_path。

    本地模式同一路径同一时间只允许一个进程打开。
    """
    path = Path(config.rag_qdrant_path)
    path.mkdir(parents=True, exist_ok=True)
    return QdrantClient(path=str(path))


def list_collections(*, client: QdrantClient | None = None) -> list[str]:
    client = client or get_client()
    return sorted(item.name for item in client.get_collections().collections)


def collection_exists(name: str, *, client: QdrantClient | None = None) -> bool:
    client = client or get_client()
    return client.collection_exists(name)


def create_collection(name: str, *, client: QdrantClient | None = None) -> None:
    client = client or get_client()
    if client.collection_exists(name):
        raise ValueError("知识库已存在")
    client.create_collection(
        collection_name=name,
        vectors_config=VectorParams(size=EMBED_DIM, distance=Distance.COSINE),
    )


def rename_collection(
    old: str, new: str, *, client: QdrantClient | None = None
) -> int:
    """把集合改名为新名称，保留全部点的 id、向量与 payload，返回迁移的点数。

    本地 Qdrant 不支持直接重命名集合：新建目标集合并分批迁移点，
    全部成功后再删除旧集合；中途失败会删除目标集合并保留原集合。
    """
    client = client or get_client()
    if not client.collection_exists(old):
        raise ValueError("知识库不存在")
    if client.collection_exists(new):
        raise ValueError("知识库已存在")
    client.create_collection(
        collection_name=new,
        vectors_config=VectorParams(size=EMBED_DIM, distance=Distance.COSINE),
    )
    written = 0
    try:
        offset: int | str | None = None
        while True:
            records, offset = client.scroll(
                collection_name=old,
                limit=256,
                offset=offset,
                with_payload=True,
                with_vectors=True,
            )
            if not records:
                break
            client.upsert(
                collection_name=new,
                points=[
                    PointStruct(
                        id=record.id,
                        vector=record.vector,
                        payload=record.payload,
                    )
                    for record in records
                ],
            )
            written += len(records)
            if offset is None:
                break
    except Exception:
        client.delete_collection(new)
        raise
    client.delete_collection(old)
    return written


def drop_collection(name: str, *, client: QdrantClient | None = None) -> bool:
    client = client or get_client()
    if not client.collection_exists(name):
        return False
    client.delete_collection(name)
    return True


def ensure_collection(
    client: QdrantClient | None = None,
    *,
    collection: str | None = None,
) -> None:
    client = client or get_client()
    name = _name(collection)
    if not client.collection_exists(name):
        client.create_collection(
            collection_name=name,
            vectors_config=VectorParams(size=EMBED_DIM, distance=Distance.COSINE),
        )


def upsert(
    points: list[PointStruct],
    *,
    collection: str | None = None,
    client: QdrantClient | None = None,
) -> None:
    client = client or get_client()
    ensure_collection(client, collection=collection)
    client.upsert(collection_name=_name(collection), points=points)


def search(
    vector: list[float],
    *,
    limit: int | None = None,
    collection: str | None = None,
    client: QdrantClient | None = None,
) -> list[ScoredPoint]:
    client = client or get_client()
    result = client.query_points(
        collection_name=_name(collection),
        query=vector,
        limit=limit or config.rag_top_k,
        with_payload=True,
    )
    return result.points


def count_points(
    *, collection: str | None = None, client: QdrantClient | None = None
) -> int:
    client = client or get_client()
    return client.count(collection_name=_name(collection), exact=True).count


def list_points(
    limit: int = 100,
    *,
    offset: int | str | None = None,
    collection: str | None = None,
    client: QdrantClient | None = None,
) -> tuple[list[Record], int | str | None]:
    """按 id 游标分页列出知识块（带 payload，不带向量）。"""
    client = client or get_client()
    points, next_offset = client.scroll(
        collection_name=_name(collection),
        limit=limit,
        offset=offset,
        with_payload=True,
        with_vectors=False,
    )
    return points, next_offset


def delete_points(
    ids: list[int | str],
    *,
    collection: str | None = None,
    client: QdrantClient | None = None,
) -> int:
    """删除指定点，返回实际存在的删除数量。"""
    client = client or get_client()
    existing = client.retrieve(
        collection_name=_name(collection),
        ids=ids,
        with_payload=False,
        with_vectors=False,
    )
    if not existing:
        return 0
    client.delete(
        collection_name=_name(collection),
        points_selector=PointIdsList(points=[point.id for point in existing]),
    )
    return len(existing)


def clear_points(
    *, collection: str | None = None, client: QdrantClient | None = None
) -> int:
    """清空集合内所有点（保留集合本身），返回清空前的数量。"""
    client = client or get_client()
    total = client.count(collection_name=_name(collection), exact=True).count
    if total:
        client.delete(
            collection_name=_name(collection),
            points_selector=Filter(),
        )
    return total
