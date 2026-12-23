from pathlib import Path

from .embedding import embed_query
from ..core.config import config
from .store import ensure_collection, search, search_bm25


def _rank(question, mode, collection, top_k, candidate_factor, rrf_k, bm25_weight):
    """保留两路候选的原始分和排名，按点 ID 融合。"""
    if mode not in ("dense", "bm25", "hybrid"):
        raise ValueError("不支持的检索方式")
    limit = top_k * candidate_factor if mode == "hybrid" else top_k
    routes = {}
    if mode != "bm25":
        routes["dense"] = search(embed_query(question), limit=limit, collection=collection)
    if mode != "dense":
        routes["bm25"] = search_bm25(question, limit=limit, collection=collection)
    hits = {}
    for route, candidates in routes.items():
        for rank, point in enumerate(candidates, 1):
            payload = point.payload or {}
            hit = hits.setdefault(point.id, {
                "id": str(point.id), "text": payload.get("text", ""),
                "source": payload.get("source", ""), "score": 0.0,
            })
            hit[f"{route}_rank"] = rank
            hit[f"{route}_score"] = float(point.score)
            if mode == "hybrid":
                # 与 Qdrant 一致，公式使用从 0 开始的名次。
                weight = bm25_weight if route == "bm25" else 1.0
                hit["score"] += weight / (rrf_k + rank - 1)
                hit["rrf_score"] = hit["score"]
            else:
                hit["score"] = float(point.score)
    results = sorted(hits.values(), key=lambda h: -h["score"])[:top_k]
    for rank, hit in enumerate(results, 1):
        hit["rank"] = rank
    return results


def ingest_file(path: str | Path) -> int:
    """占位：把文件灌入知识库，返回写入的块数。

    实现步骤：
    1. parse_document(path) 得到纯文本
    2. split_text(text) 按 config.rag_chunk_size / rag_chunk_overlap 切分
    3. embed_texts(chunks) 向量化
    4. 组装 PointStruct(id, vector, payload={"source": str(path), "text": chunk})
    5. store.upsert(points)
    """
    raise NotImplementedError("RAG ingest 尚未实现")


def retrieve(
    question: str,
    *,
    top_k: int | None = None,
    collection: str | None = None,
    mode: str | None = None,
    candidate_factor: int = 4,
    rrf_k: int = 2,
    bm25_weight: float = 1.0,
) -> list[dict]:
    """把问题向量化后检索最相似的知识块。

    空问题直接返回空列表；top_k 缺省时由 store 使用 config.rag_top_k；
    collection 缺省时作用于 config.rag_collection。
    返回 [{"text", "source", "score"}]，payload 缺字段时用空字符串兜底。
    """
    if top_k is not None and top_k <= 0:
        raise ValueError("top_k 必须大于 0")
    if not question.strip():
        return []
    ensure_collection(collection=collection)
    if mode is not None:
        return _rank(question, mode, collection, top_k or config.rag_top_k,
                     candidate_factor, rrf_k, bm25_weight)
    vector = embed_query(question)
    return [
        {
            "text": (hit.payload or {}).get("text", ""),
            "source": (hit.payload or {}).get("source", ""),
            "score": float(hit.score),
        }
        for hit in search(vector, limit=top_k, collection=collection)
    ]


def answer(question: str, *, top_k: int | None = None) -> str:
    """占位：检索 + 上下文组装 + 生成。

    实现步骤：
    1. retrieve(question, top_k=top_k)
    2. 把各块 text 拼接成上下文（注明来源）
    3. 调用 app/service/llm.py 的 chat_completion，让模型只依据上下文作答
    """
    raise NotImplementedError("RAG 生成尚未实现")
