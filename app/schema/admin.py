from datetime import datetime

from pydantic import BaseModel


class ToolCallPublic(BaseModel):
    tool_call_id: str
    name: str
    arguments: str
    result: str | None
    status: str
    duration_ms: int | None


class LlmLogItem(BaseModel):
    id: int
    turn_id: str
    session_id: str
    endpoint: str
    round: int
    model: str
    status: str
    duration_ms: int
    total_tokens: int | None
    tool_count: int
    created_at: datetime


class LlmLogList(BaseModel):
    items: list[LlmLogItem]
    total: int


class LlmLogDetail(BaseModel):
    id: int
    turn_id: str
    session_id: str
    endpoint: str
    round: int
    model: str
    request_messages: list | str
    response_content: str | None
    status: str
    error: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    duration_ms: int
    created_at: datetime
    tools: list[ToolCallPublic]
