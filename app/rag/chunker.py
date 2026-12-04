from ..core.config import config


def split_text(
    text: str, *, size: int | None = None, overlap: int | None = None
) -> list[str]:
    """按字符窗口切分文本，相邻块重叠 overlap 个字符。

    size/overlap 缺省时读 config.rag_chunk_size / config.rag_chunk_overlap。
    """
    size = config.rag_chunk_size if size is None else size
    overlap = config.rag_chunk_overlap if overlap is None else overlap
    if size <= 0:
        raise ValueError("size 必须大于 0")
    if overlap < 0 or overlap >= size:
        raise ValueError("overlap 必须满足 0 <= overlap < size")

    text = text.strip()
    if not text:
        return []

    step = size - overlap
    chunks: list[str] = []
    for start in range(0, len(text), step):
        chunk = text[start : start + size]
        # 尾部剩余长度不超过 overlap 时，全被上一块覆盖，不重复收尾
        if chunks and chunk in chunks[-1]:
            continue
        chunks.append(chunk)
    return chunks
