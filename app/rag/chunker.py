import re

from ..core.config import config

_MODES = {"fixed", "line", "paragraph"}


def split_text(
    text: str,
    *,
    size: int | None = None,
    overlap: int | None = None,
    mode: str = "fixed",
) -> list[str]:
    """按固定长度、换行或段落切分文本。

    size/overlap 缺省时读 config.rag_chunk_size / config.rag_chunk_overlap。
    分隔符模式先拆行/段，再把相邻单元合并到 size 以内；超长单元退回定长切分。
    """
    size = config.rag_chunk_size if size is None else size
    overlap = config.rag_chunk_overlap if overlap is None else overlap
    if size <= 0:
        raise ValueError("size 必须大于 0")
    if overlap < 0 or overlap >= size:
        raise ValueError("overlap 必须满足 0 <= overlap < size")
    if mode not in _MODES:
        raise ValueError("mode 必须为 fixed/line/paragraph")

    if not text.strip():
        return []
    if mode == "fixed":
        return _split_fixed(text.strip(), size, overlap)
    return _split_by_units(text, mode, size, overlap)


def _split_fixed(text: str, size: int, overlap: int) -> list[str]:
    step = size - overlap
    chunks: list[str] = []
    for start in range(0, len(text), step):
        chunk = text[start : start + size]
        # 尾部剩余长度不超过 overlap 时，全被上一块覆盖，不重复收尾
        if chunks and chunk in chunks[-1]:
            continue
        chunks.append(chunk)
    return chunks


def _split_units(text: str, mode: str) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if mode == "line":
        raw = text.split("\n")
    else:
        raw = re.split(r"\n\s*\n", text)
    return [unit for unit in raw if unit.strip()]


def _carry_back(
    units: list[str], overlap: int, size: int, next_unit: str, join: str
) -> list[str]:
    carried: list[str] = []
    for unit in reversed(units):
        candidate = [unit, *carried]
        if len(join.join(candidate)) > overlap:
            break
        if len(join.join([*candidate, next_unit])) > size:
            break
        carried = candidate
    return carried


def _split_by_units(text: str, mode: str, size: int, overlap: int) -> list[str]:
    join = "\n" if mode == "line" else "\n\n"
    built: list[list[str] | str] = []
    current: list[str] = []
    for unit in _split_units(text, mode):
        if len(unit) > size:
            if current:
                built.append(current)
                current = []
            built.extend(_split_fixed(unit, size, overlap))
            continue
        if current and len(join.join([*current, unit])) > size:
            built.append(current)
            current = _carry_back(current, overlap, size, unit, join)
        current.append(unit)
    if current:
        built.append(current)
    return [chunk if isinstance(chunk, str) else join.join(chunk) for chunk in built]
