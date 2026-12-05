import re
from typing import Literal, get_args

from ..core.config import config

Mode = Literal["fixed", "line", "paragraph"]
_MODES = set(get_args(Mode))

# 单个超长单元硬切时，窗口文本总量超过此值直接拒绝，避免为大量空白窗口做无谓切片
_MAX_WINDOW_COPY_CHARS = 50_000_000


def split_text(
    text: str,
    *,
    size: int | None = None,
    overlap: int | None = None,
    mode: Mode = "fixed",
    max_chunks: int | None = None,
) -> list[str]:
    """按固定长度、换行或段落切分文本。

    size/overlap 缺省时读 config.rag_chunk_size / config.rag_chunk_overlap。
    分隔符模式先拆行/段，再把相邻单元合并到 size 以内；超长单元退回定长切分。
    超长单元硬切后，下一个单元从头开始，不做整单元回带。
    max_chunks 用于边切边检查块数上限，避免先生成海量块再判断。
    """
    size = config.rag_chunk_size if size is None else size
    overlap = config.rag_chunk_overlap if overlap is None else overlap
    if size <= 0:
        raise ValueError("size 必须大于 0")
    if overlap < 0 or overlap >= size:
        raise ValueError("overlap 必须满足 0 <= overlap < size")
    if mode not in _MODES:
        raise ValueError("mode 必须为 fixed/line/paragraph")
    if max_chunks is not None and max_chunks < 0:
        raise ValueError("max_chunks 必须不小于 0")

    if not text.strip():
        return []
    if mode == "fixed":
        return _split_fixed(text.strip(), size, overlap, max_chunks)
    return _split_by_units(text, mode, size, overlap, max_chunks)


def _limit_error(max_chunks: int) -> ValueError:
    return ValueError(f"切分块数超过 {max_chunks} 上限")


def _fixed_chunk_count(n: int, size: int, overlap: int) -> int:
    """按窗口推进规则预先算出会保留的块数，避免先分配整块列表再判断上限。"""
    if n <= 0:
        return 0
    if n <= size:
        return 1
    step = size - overlap
    full = (n - size) // step
    return full + 1 + (1 if n > full * step + size else 0)


def _count_nonblank_windows(
    text: str, size: int, overlap: int, limit: int
) -> int:
    """按窗口推进规则数非空白块，超过 limit 立即返回，不分配块列表。"""
    step = size - overlap
    count = 0
    prev_end = 0
    kept = False
    for start in range(0, len(text), step):
        chunk = text[start : start + size]
        if kept and start + len(chunk) <= prev_end:
            continue
        kept = True
        prev_end = start + len(chunk)
        if chunk.strip():
            count += 1
            if count > limit:
                return count
    return count


def _split_fixed(
    text: str, size: int, overlap: int, max_chunks: int | None = None
) -> list[str]:
    """按 step 窗口切分，仅当整窗已被上一保留窗按位置覆盖时跳过尾窗。"""
    if max_chunks is not None and _fixed_chunk_count(len(text), size, overlap) > max_chunks:
        raise _limit_error(max_chunks)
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


def _split_by_units(
    text: str, mode: Mode, size: int, overlap: int, max_chunks: int | None = None
) -> list[str]:
    """按行/段合并到 size 内，回带重叠仅限整单元；超长单元退回定长硬切。"""
    join = "\n" if mode == "line" else "\n\n"
    built: list[list[str] | str] = []
    current: list[str] = []
    total = 0

    def add(entry: list[str]) -> None:
        nonlocal total
        built.append(entry)
        total += 1
        if max_chunks is not None and total > max_chunks:
            raise _limit_error(max_chunks)

    for unit in _split_units(text, mode):
        if len(unit) > size:
            if current:
                add(current)
                current = []
            raw = _fixed_chunk_count(len(unit), size, overlap)
            if max_chunks is not None and raw * size > _MAX_WINDOW_COPY_CHARS:
                raise ValueError("切分代价过高，请增大 Chunk Size 或减小 Chunk Overlap")
            remaining = None if max_chunks is None else max_chunks - total
            if remaining is not None and (
                _count_nonblank_windows(unit, size, overlap, remaining) > remaining
            ):
                raise _limit_error(max_chunks)
            pieces = [
                piece for piece in _split_fixed(unit, size, overlap) if piece.strip()
            ]
            built.extend(pieces)
            total += len(pieces)
            continue
        if current and len(join.join([*current, unit])) > size:
            add(current)
            current = _carry_back(current, overlap, size, unit, join)
        current.append(unit)
    if current:
        add(current)
    chunks = [chunk if isinstance(chunk, str) else join.join(chunk) for chunk in built]
    return [chunk for chunk in chunks if chunk.strip()]
