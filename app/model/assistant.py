from uuid import uuid4

from sqlalchemy import JSON, Text
from sqlmodel import Field, SQLModel


class KnowledgeAssistant(SQLModel, table=True):
    # 直接作为 ChatSession.agent，保持在现有 32 字符限制内。
    id: str = Field(default_factory=lambda: 'kb_' + uuid4().hex[:29], primary_key=True, max_length=32)
    label: str = Field(max_length=64, unique=True)
    prompt: str = Field(sa_type=Text)
    bases: list[str] = Field(sa_type=JSON)
