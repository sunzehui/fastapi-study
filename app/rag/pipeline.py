from pathlib import Path

from .embedding import embed_query
from .store import ensure_collection, search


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
