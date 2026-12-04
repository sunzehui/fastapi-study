from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Text
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class ChatSession(SQLModel, table=True):
    __tablename__ = "chat_session"

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True, max_length=32)
    title: str = Field(default="新对话")
    agent: str = Field(default="ledger", index=True, max_length=32)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class ChatMessage(SQLModel, table=True):
    __tablename__ = "chat_message"

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(foreign_key="chat_session.id", index=True, max_length=32)
    role: str
    content: str = Field(sa_type=Text)
    created_at: datetime = Field(default_factory=utcnow)