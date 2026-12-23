from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from qdrant_client.models import PointStruct

from ..rag.chunker import Mode
from ..rag.embedding import EMBED_DIM

ChunkMode = Mode

MAX_CHUNK_SIZE = 8000
MAX_SPLIT_TEXT = 10 * 1024 * 1024


class UploadResult(BaseModel):
    name: str
    chars: int
    text: str


class ChunkItem(BaseModel):
    index: int
    chars: int
    text: str


class SplitRequest(BaseModel):
    text: str
    mode: ChunkMode = "fixed"
    size: int = Field(ge=1, le=MAX_CHUNK_SIZE)
    overlap: int = Field(ge=0)

    @field_validator("text")
    @classmethod
    def _text_within_limit(cls, value: str) -> str:
        if len(value) > MAX_SPLIT_TEXT:
            raise ValueError(f"文本超过 {MAX_SPLIT_TEXT:,} 字符上限")
        return value

    @model_validator(mode="after")
    def _overlap_less_than_size(self) -> "SplitRequest":
        if self.overlap >= self.size:
            raise ValueError("overlap 必须小于 size")
        return self


class SplitResult(BaseModel):
    mode: ChunkMode
    size: int
    overlap: int
    char_count: int
    chunk_count: int
    chunks: list[ChunkItem]


MAX_EMBED_CHUNKS = 2500
MAX_EMBED_TEXT = 1_000_000


class EmbedTextsRequest(BaseModel):
    source: str = ""
    chunks: list[ChunkItem]

    @field_validator("chunks")
    @classmethod
    def _chunks_within_limit(cls, value: list[ChunkItem]) -> list[ChunkItem]:
        if len(value) > MAX_EMBED_CHUNKS:
            raise ValueError(f"向量化块数超过 {MAX_EMBED_CHUNKS} 上限")
        return value

    @model_validator(mode="after")
    def _text_within_limit(self) -> "EmbedTextsRequest":
        total = sum(len(chunk.text) for chunk in self.chunks)
        if total > MAX_EMBED_TEXT:
            raise ValueError(f"向量化文本超过 {MAX_EMBED_TEXT:,} 字符上限")
        return self


class EmbedTextsResult(BaseModel):
    dim: int
    count: int
    chunks: list[PointStruct]


class IngestRequest(BaseModel):
    source: str = Field(min_length=1)
    points: list[PointStruct]

    @field_validator("points")
    @classmethod
    def _points_within_limit(cls, value: list[PointStruct]) -> list[PointStruct]:
        if len(value) > MAX_EMBED_CHUNKS:
            raise ValueError(f"入库块数超过 {MAX_EMBED_CHUNKS} 上限")
        return value

    @model_validator(mode="after")
    def _points_valid(self) -> "IngestRequest":
        seen: set[int] = set()
        for point in self.points:
            if not isinstance(point.id, int) or isinstance(point.id, bool):
                raise ValueError("块 id 必须是整数")
            if point.id < 0:
                raise ValueError("块 id 必须是非负整数")
            if point.id in seen:
                raise ValueError("块 id 不能重复")
            seen.add(point.id)
            if not isinstance(point.vector, list) or len(point.vector) != EMBED_DIM:
                raise ValueError(f"向量维度必须为 {EMBED_DIM}")
            payload = point.payload or {}
            if not isinstance(payload.get("text"), str):
                raise ValueError("payload 缺少 text")
        return self


class IngestResult(BaseModel):
    written: int
    collection: str


MAX_SEARCH_TOP_K = 20


class SearchRequest(BaseModel):
    mode: Literal["dense", "bm25", "hybrid"] | None = None
    question: str
    top_k: int | None = Field(default=None, ge=1, le=MAX_SEARCH_TOP_K)

    candidate_factor: int = Field(default=4, ge=1, le=10)
    rrf_k: int = Field(default=2, ge=1, le=100)
    bm25_weight: float = Field(default=1.0, ge=0.1, le=5.0)

    @field_validator("question")
    @classmethod
    def _question_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("问题不能为空")
        return value


class SearchHit(BaseModel):
    id: str | None = None
    rank: int | None = None
    dense_score: float | None = None
    dense_rank: int | None = None
    bm25_score: float | None = None
    bm25_rank: int | None = None
    rrf_score: float | None = None
    text: str
    source: str
    score: float


class SearchResult(BaseModel):
    count: int
    hits: list[SearchHit]


DEFAULT_ITEMS_LIMIT = 20
MAX_ITEMS_LIMIT = 100


class KnowledgeItem(BaseModel):
    id: str
    source: str
    index: int | None = None
    text: str


class ItemsResult(BaseModel):
    total: int
    count: int
    next_offset: str | None
    items: list[KnowledgeItem]


class DeleteResult(BaseModel):
    deleted: int


MAX_BASE_NAME_LEN = 32


def _clean_base_name(value: str) -> str:
    name = value.strip()
    if not name:
        raise ValueError("知识库名称不能为空")
    if len(name) > MAX_BASE_NAME_LEN:
        raise ValueError(f"知识库名称不能超过 {MAX_BASE_NAME_LEN} 个字符")
    if "/" in name:
        raise ValueError("知识库名称不能包含 /")
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise ValueError("知识库名称不能包含控制字符")
    return name


class CreateBaseRequest(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: str) -> str:
        return _clean_base_name(value)


class RenameBaseRequest(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: str) -> str:
        return _clean_base_name(value)


class BaseInfo(BaseModel):
    name: str
    count: int


class BaseListResult(BaseModel):
    bases: list[BaseInfo]
