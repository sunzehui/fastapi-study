from pydantic import BaseModel, Field, model_validator

from ..rag.chunker import Mode

ChunkMode = Mode

MAX_CHUNK_SIZE = 8000
MAX_SPLIT_TEXT = 10_000_000


class UploadResult(BaseModel):
    name: str
    chars: int
    text: str


class ChunkItem(BaseModel):
    index: int
    chars: int
    text: str


class SplitRequest(BaseModel):
    text: str = Field(max_length=MAX_SPLIT_TEXT)
    mode: ChunkMode = "fixed"
    size: int = Field(ge=1, le=MAX_CHUNK_SIZE)
    overlap: int = Field(ge=0)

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
