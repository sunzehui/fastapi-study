from pathlib import Path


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


def retrieve(question: str, *, top_k: int | None = None) -> list[dict]:
    """占位：按问题检索相关块。

    实现步骤：
    1. embed_query(question)
    2. store.search(vector, limit=top_k)
    3. 把 ScoredPoint 转成 {"text": ..., "source": ..., "score": ...}
    """
    raise NotImplementedError("RAG 检索尚未实现")


def answer(question: str, *, top_k: int | None = None) -> str:
    """占位：检索 + 上下文组装 + 生成。

    实现步骤：
    1. retrieve(question, top_k=top_k)
    2. 把各块 text 拼接成上下文（注明来源）
    3. 调用 app/service/llm.py 的 chat_completion，让模型只依据上下文作答
    """
    raise NotImplementedError("RAG 生成尚未实现")
