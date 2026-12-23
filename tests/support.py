from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

import app.core.database as database
from app.model.assistant import KnowledgeAssistant
from app.model.chat import ChatMessage, ChatSession
from app.agents.ledger.model import LedgerEntry, LedgerPending
from app.model.llm_log import LlmCallLog, LlmToolCall

test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
database.engine = test_engine
database.init_db()


def reset_db() -> None:
    with Session(test_engine) as session:
        for row in session.exec(select(KnowledgeAssistant)).all():
            session.delete(row)
        for row in session.exec(select(LlmToolCall)).all():
            session.delete(row)
        for row in session.exec(select(LlmCallLog)).all():
            session.delete(row)
        for row in session.exec(select(ChatMessage)).all():
            session.delete(row)
        for row in session.exec(select(ChatSession)).all():
            session.delete(row)
        for row in session.exec(select(LedgerEntry)).all():
            session.delete(row)
        for row in session.exec(select(LedgerPending)).all():
            session.delete(row)
        session.commit()


def make_session() -> str:
    with Session(test_engine) as session:
        chat_session = ChatSession()
        session.add(chat_session)
        session.commit()
        session.refresh(chat_session)
        return chat_session.id


def stored_messages() -> list[tuple[str, str, str]]:
    with Session(test_engine) as session:
        rows = session.exec(select(ChatMessage).order_by(ChatMessage.id)).all()
    return [(row.session_id, row.role, row.content) for row in rows]