from datetime import datetime

from pydantic import BaseModel


class SessionPublic(BaseModel):
    id: str
    title: str
    agent: str
    agent_label: str
    created_at: datetime
    updated_at: datetime


class MessagePublic(BaseModel):
    role: str
    content: str
    created_at: datetime


class SessionDetail(SessionPublic):
    messages: list[MessagePublic]