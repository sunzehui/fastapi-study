import re
from typing import Literal, get_args

from ..core.config import config

Mode = Literal["fixed", "line", "paragraph"]
_MODES = set(get_args(Mode))


def split_text(
    text: str,
    *,
    size: int | None = None,
    overlap: int | None = None,
    mode: Mode = "fixed",
) -> list[str]:
    """按固定长度、换行或段落切分文本。

    size/overlap 缺省时读 config.rag_chunk_size / config.rag_chunk_overlap。
    分隔符模式先拆行/段，再把相邻单元合并到 size 以内；超长单元退回定长切分。
    超长单元硬切后，下一个单元从头开始，不做整单元回带。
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
    """按 step 窗口切分，仅当整窗已被上一保留窗按位置覆盖时跳过尾窗。"""
    step = size - overlap
    chunks: list[str] = []
    prev_end = 0
    for start in range(0, len(text), step):
        chunk = text[start : start + size]
        # 只有整块已被上一块按位置完全覆盖时才跳过，避免丢弃重复文本的尾窗
        if chunks and start + len(chunk) <= prev_end:
            continue
        chunks.append(chunk)
        prev_end = start + len(chunk)
    return chunks


def _split_units(text: str, mode: Mode) -> list[str]:
    """把文本拆成非空的行或段落单元（统一换行符，丢弃空白单元）。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if mode == "line":
        raw = text.split("\n")
    else:
        raw = re.split(r"\n\s*\n", text)
    return [unit for unit in raw if unit.strip()]


def _carry_back(
    units: list[str], overlap: int, size: int, next_unit: str, join: str
) -> list[str]:
    """回带前一块中的整单元作为重叠；只带整单元，总长受 overlap 与 size 双重限制。"""
    carried: list[str] = []
    for unit in reversed(units):
        candidate = [unit, *carried]
        if len(join.join(candidate)) > overlap:
            break
        if len(join.join([*candidate, next_unit])) > size:
            break
        carried = candidate
    return carried


def _split_by_units(text: str, mode: Mode, size: int, overlap: int) -> list[str]:
    """按行/段合并到 size 内，回带重叠仅限整单元；超长单元退回定长硬切。"""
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
    chunks = [chunk if isinstance(chunk, str) else join.join(chunk) for chunk in built]
    return [chunk for chunk in chunks if chunk.strip()]
