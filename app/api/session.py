from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from ..agents.registry import DEFAULT_AGENT, get_agent
from ..core.database import get_session
from ..model.chat import ChatMessage, ChatSession
from ..schema.session import SessionDetail, SessionPublic

router = APIRouter(
    prefix="/api/sessions",
    tags=["sessions"],
    responses={404: {"description": "会话不存在"}},
)


class SessionCreate(BaseModel):
    agent: str = DEFAULT_AGENT


def _agent_label(name: str) -> str:
    try:
        return get_agent(name).label
    except ValueError:
        return name


def to_public(chat_session: ChatSession) -> dict:
    return {
        "id": chat_session.id,
        "title": chat_session.title,
        "agent": chat_session.agent,
        "agent_label": _agent_label(chat_session.agent),
        "created_at": chat_session.created_at,
        "updated_at": chat_session.updated_at,
    }


@router.get("", response_model=list[SessionPublic])
def list_sessions(db: Session = Depends(get_session)):
    sessions = db.exec(
        select(ChatSession).order_by(ChatSession.updated_at.desc())
    ).all()
    return [to_public(item) for item in sessions]


@router.post("", response_model=SessionPublic, status_code=201)
def create_session(body: SessionCreate = SessionCreate(), db: Session = Depends(get_session)):
    try:
        get_agent(body.agent)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    chat_session = ChatSession(agent=body.agent)
    db.add(chat_session)
    db.commit()
    db.refresh(chat_session)
    return to_public(chat_session)


@router.get("/{session_id}", response_model=SessionDetail)
def get_session_detail(session_id: str, db: Session = Depends(get_session)):
    chat_session = db.get(ChatSession, session_id)
    if chat_session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    messages = db.exec(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id)
    ).all()
    return {
        **to_public(chat_session),
        "messages": [
            {"role": row.role, "content": row.content, "created_at": row.created_at}
            for row in messages
        ],
    }


@router.delete("/{session_id}", status_code=204)
def delete_session(session_id: str, db: Session = Depends(get_session)):
    chat_session = db.get(ChatSession, session_id)
    if chat_session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    for message in db.exec(
        select(ChatMessage).where(ChatMessage.session_id == session_id)
    ).all():
        db.delete(message)
    db.delete(chat_session)
    db.commit()