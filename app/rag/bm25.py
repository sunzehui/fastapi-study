"""中文 BM25：文档侧计算饱和词频，稀有度由 Qdrant 的 IDF modifier 计算。"""
import re
from collections import Counter
from hashlib import blake2s
from unicodedata import normalize

import jieba
from qdrant_client.models import SparseVector

_PARTS = re.compile(r'[\u3400-\u9fff]+|[a-z0-9_]+(?:[.-][a-z0-9_]+)*|[^\W_]+')
# 用固定参考长度使增量入库不必重算旧块。修改编码参数时需重建稀疏索引。
_K1, _B, _AVG_LEN = 1.2, 0.75, 200


def tokenize(text: str):
    for part in _PARTS.findall(normalize('NFKC', text).casefold()):
        if '\u3400' <= part[0] <= '\u9fff':
            yield from jieba.cut_for_search(part, HMM=False)
        else:
            yield part


def encode(text: str, *, query: bool = False) -> SparseVector:
    counts = Counter(int.from_bytes(blake2s(t.encode(), digest_size=4).digest(), 'big')
                     for t in tokenize(text))
    norm = _K1 * (1 - _B + _B * counts.total() / _AVG_LEN)
    indices = sorted(counts)
    values = [1.0 if query else (_K1 + 1) * counts[i] / (counts[i] + norm)
              for i in indices]
    return SparseVector(indices=indices, values=values)
