from typing import Literal

from pydantic import BaseModel, Field, model_validator

ChunkMode = Literal["fixed", "line", "paragraph"]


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
    size: int = Field(ge=1)
    overlap: int = Field(ge=0)

    @model_validator(mode="after")
    def _overlap_less_than_size(self):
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
