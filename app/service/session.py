from datetime import UTC, datetime

from sqlmodel import Session, select

from ..model.chat import ChatMessage, ChatSession

TITLE_MAX = 20
DEFAULT_TITLE = "新对话"


def make_title(text: str) -> str:
    flat = " ".join(str(text or "").split())
    if not flat:
        return DEFAULT_TITLE
    if len(flat) > TITLE_MAX:
        return flat[:TITLE_MAX] + "…"
    return flat


# 创建 session 数据库信息
def append_message(
    db: Session,
    chat_session: ChatSession,
    role: str,
    content: str,
) -> None:
    has_messages = (
        db.exec(
            select(ChatMessage.id)
            .where(ChatMessage.session_id == chat_session.id)
            .limit(1)
        ).first()
        is not None
    )
    if role == "user" and not has_messages:
        chat_session.title = make_title(content)
    chat_session.updated_at = datetime.now(UTC)
    db.add(ChatMessage(session_id=chat_session.id, role=role, content=content))
    db.add(chat_session)
    db.commit()
