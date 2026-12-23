from datetime import UTC, datetime

from sqlalchemy import Text, func
from sqlmodel import Field, Session, SQLModel, select

from .chat import utcnow


def _long_text() -> Text:
    # 长上下文/工具参数可能很大，PostgreSQL 下使用不限长度的 TEXT
    return Text()


class LlmCallLog(SQLModel, table=True):
    __tablename__ = "llm_call_log"

    id: int | None = Field(default=None, primary_key=True)
    turn_id: str = Field(index=True, max_length=32)
    session_id: str = Field(default="", index=True, max_length=32)
    endpoint: str = Field(default="chat", max_length=16)
    round: int = Field(default=0)
    model: str = Field(default="")
    request_messages: str = Field(sa_type=_long_text())
    response_content: str | None = Field(default=None, sa_type=_long_text())
    status: str = Field(default="success", index=True, max_length=16)
    error: str | None = Field(default=None, sa_type=_long_text())
    prompt_tokens: int | None = Field(default=None)
    completion_tokens: int | None = Field(default=None)
    total_tokens: int | None = Field(default=None)
    duration_ms: int = Field(default=0)
    created_at: datetime = Field(default_factory=utcnow, index=True)


class LlmToolCall(SQLModel, table=True):
    __tablename__ = "llm_tool_call"

    id: int | None = Field(default=None, primary_key=True)
    log_id: int = Field(foreign_key="llm_call_log.id", index=True)
    tool_call_id: str = Field(default="", max_length=64)
    name: str = Field(default="", index=True, max_length=64)
    arguments: str = Field(default="", sa_type=_long_text())
    result: str | None = Field(default=None, sa_type=_long_text())
    status: str = Field(default="pending", max_length=16)
    duration_ms: int | None = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)


def create_call_log(
    db: Session,
    *,
    turn_id: str,
    session_id: str,
    endpoint: str,
    round: int,
    model: str,
    request_messages: str,
    response_content: str | None = None,
    status: str = "success",
    error: str | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    total_tokens: int | None = None,
    duration_ms: int = 0,
    created_at: datetime | None = None,
    tool_calls: list[dict] | None = None,
) -> LlmCallLog:
    log = LlmCallLog(
        turn_id=turn_id,
        session_id=session_id,
        endpoint=endpoint,
        round=round,
        model=model,
        request_messages=request_messages,
        response_content=response_content,
        status=status,
        error=error,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        duration_ms=duration_ms,
        created_at=_as_aware_utc(created_at or utcnow()),
    )
    db.add(log)
    db.commit()
    db.refresh(log)

    for call in tool_calls or []:
        function = call.get("function") or {}
        db.add(
            LlmToolCall(
                log_id=log.id,
                tool_call_id=str(call.get("id") or ""),
                name=str(function.get("name") or ""),
                arguments=str(function.get("arguments") or ""),
            )
        )
    db.commit()
    return log


def finish_tool(
    db: Session,
    log_id: int,
    tool_call_id: str,
    *,
    result: str,
    status: str,
    duration_ms: int,
) -> None:
    row = db.exec(
        select(LlmToolCall).where(
            LlmToolCall.log_id == log_id,
            LlmToolCall.tool_call_id == tool_call_id,
        )
    ).first()
    if row is None:
        return
    row.result = result
    row.status = status
    row.duration_ms = duration_ms
    db.add(row)
    db.commit()


def _as_aware_utc(value: datetime) -> datetime:
    # SQLModel UTCDateTime rejects naive datetimes; treat them as UTC.
    return value if value.utcoffset() is not None else value.replace(tzinfo=UTC)


def _conditions(
    *,
    session_id: str | None,
    model: str | None,
    status: str | None,
    start: datetime | None,
    end: datetime | None,
) -> list:
    conditions = []
    if session_id:
        conditions.append(LlmCallLog.session_id == session_id)
    if model:
        conditions.append(LlmCallLog.model.contains(model))
    if status:
        conditions.append(LlmCallLog.status == status)
    if start:
        conditions.append(LlmCallLog.created_at >= _as_aware_utc(start))
    if end:
        conditions.append(LlmCallLog.created_at <= _as_aware_utc(end))
    return conditions


def list_logs(
    db: Session,
    *,
    session_id: str | None = None,
    model: str | None = None,
    status: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[LlmCallLog]:
    stmt = select(LlmCallLog)
    for condition in _conditions(
        session_id=session_id, model=model, status=status, start=start, end=end
    ):
        stmt = stmt.where(condition)
    stmt = stmt.order_by(LlmCallLog.id.desc()).offset(offset).limit(limit)
    return list(db.exec(stmt).all())


def count_logs(
    db: Session,
    *,
    session_id: str | None = None,
    model: str | None = None,
    status: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> int:
    stmt = select(func.count()).select_from(LlmCallLog)
    for condition in _conditions(
        session_id=session_id, model=model, status=status, start=start, end=end
    ):
        stmt = stmt.where(condition)
    return db.exec(stmt).one()


def tool_counts(db: Session, log_ids: list[int]) -> dict[int, int]:
    if not log_ids:
        return {}
    rows = db.exec(
        select(LlmToolCall.log_id, func.count())
        .where(LlmToolCall.log_id.in_(log_ids))
        .group_by(LlmToolCall.log_id)
    ).all()
    return {log_id: count for log_id, count in rows}


def get_log(db: Session, log_id: int) -> LlmCallLog | None:
    return db.get(LlmCallLog, log_id)


def list_tools(db: Session, log_id: int) -> list[LlmToolCall]:
    return list(
        db.exec(
            select(LlmToolCall)
            .where(LlmToolCall.log_id == log_id)
            .order_by(LlmToolCall.id)
        ).all()
    )
