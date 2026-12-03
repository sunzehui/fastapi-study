import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session

from ..core.database import get_session
from ..model import llm_log as crud
from ..schema.admin import LlmLogDetail, LlmLogList

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    responses={404: {"description": "调用日志不存在"}},
)


@router.get("/llm-logs", response_model=LlmLogList)
def list_llm_logs(
    session_id: str | None = None,
    model: str | None = None,
    status: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_session),
):
    filters = {
        "session_id": session_id,
        "model": model,
        "status": status,
        "start": start,
        "end": end,
    }
    total = crud.count_logs(db, **filters)
    logs = crud.list_logs(db, **filters, limit=limit, offset=offset)
    counts = crud.tool_counts(db, [log.id for log in logs])
    items = [
        {
            "id": log.id,
            "turn_id": log.turn_id,
            "session_id": log.session_id,
            "endpoint": log.endpoint,
            "round": log.round,
            "model": log.model,
            "status": log.status,
            "duration_ms": log.duration_ms,
            "total_tokens": log.total_tokens,
            "tool_count": counts.get(log.id, 0),
            "created_at": log.created_at,
        }
        for log in logs
    ]
    return {"items": items, "total": total}


@router.get("/llm-logs/{log_id}", response_model=LlmLogDetail)
def get_llm_log(log_id: int, db: Session = Depends(get_session)):
    log = crud.get_log(db, log_id)
    if log is None:
        raise HTTPException(status_code=404, detail="调用日志不存在")

    try:
        request_messages = json.loads(log.request_messages)
    except (json.JSONDecodeError, TypeError):
        request_messages = log.request_messages

    tools = crud.list_tools(db, log_id)
    return {
        "id": log.id,
        "turn_id": log.turn_id,
        "session_id": log.session_id,
        "endpoint": log.endpoint,
        "round": log.round,
        "model": log.model,
        "request_messages": request_messages,
        "response_content": log.response_content,
        "status": log.status,
        "error": log.error,
        "prompt_tokens": log.prompt_tokens,
        "completion_tokens": log.completion_tokens,
        "total_tokens": log.total_tokens,
        "duration_ms": log.duration_ms,
        "created_at": log.created_at,
        "tools": [
            {
                "tool_call_id": tool.tool_call_id,
                "name": tool.name,
                "arguments": tool.arguments,
                "result": tool.result,
                "status": tool.status,
                "duration_ms": tool.duration_ms,
            }
            for tool in tools
        ],
    }
