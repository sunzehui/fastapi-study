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
from . import bm25
from threading import RLock
from qdrant_client import models as m

_index_lock = RLock()
_SPARSE = {"bm25": m.SparseVectorParams(modifier=m.Modifier.IDF)}


def _ensure_sparse(client: QdrantClient, name: str) -> None:
    """旧库保留未命名的稠密向量，按需追加稀疏索引。"""
    params = client.get_collection(name).config.params
    if "bm25" not in (params.sparse_vectors or {}):
        client.create_vector_name(name, "bm25", m.SparseVectorNameConfig(
            sparse=m.SparseVectorConfig(modifier=m.Modifier.IDF)))


def search_bm25(question: str, *, collection: str | None, limit: int) -> list[ScoredPoint]:
    query = bm25.encode(question, query=True)
    if not query.indices:
        return []
    client, name = get_client(), _name(collection)
    with _index_lock:
        _ensure_sparse(client, name)
        # 已补齐的点不再加载；中断后下一次检索可继续。
        missing = Filter(must_not=[m.HasVectorCondition(has_vector="bm25")])
        offset = None
        while True:
            rows, offset = client.scroll(name, scroll_filter=missing, limit=256,
                                         offset=offset, with_payload=["text"], with_vectors=False)
            if rows:
                client.update_vectors(name, points=[
                    m.PointVectors(id=row.id, vector={"bm25": bm25.encode((row.payload or {}).get("text") or "")})
                    for row in rows
                ])
            if offset is None:
                break
        return client.query_points(name, query=query, using="bm25", limit=limit,
                                   with_payload=True, score_threshold=0.0).points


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
        sparse_vectors_config=_SPARSE,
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
        sparse_vectors_config=_SPARSE,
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
        create_collection(name, client=client)


def upsert(
    points: list[PointStruct],
    *,
    collection: str | None = None,
    client: QdrantClient | None = None,
) -> None:
    client = client or get_client()
    ensure_collection(client, collection=collection)
    name = _name(collection)
    indexed = []
    for point in points:
        vectors = {"": point.vector} if isinstance(point.vector, list) else dict(point.vector)
        vectors["bm25"] = bm25.encode((point.payload or {}).get("text") or "")
        indexed.append(point.model_copy(update={"vector": vectors}))
    with _index_lock:
        _ensure_sparse(client, name)
        client.upsert(collection_name=name, points=indexed)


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
