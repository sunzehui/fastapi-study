from sqlalchemy.pool import NullPool
from sqlmodel import Session, SQLModel, create_engine, select

import app.core.database as database
from app.core.config import config
from app.agents.ledger.model import LedgerEntry, LedgerPending
from app.model.assistant import KnowledgeAssistant
from app.model.chat import ChatMessage, ChatSession
from app.model.llm_log import LlmCallLog, LlmToolCall
from db_config import load_test_database_url

TEST_DATABASE_URL = load_test_database_url(config.database_url)
test_engine = create_engine(
    TEST_DATABASE_URL,
    poolclass=NullPool,
    pool_pre_ping=True,
    connect_args={"options": "-c TimeZone=UTC"},
)
database.engine = test_engine
database.init_db()


def reset_db() -> None:
    tables = ", ".join(f'"{name}"' for name in sorted(SQLModel.metadata.tables))
    with test_engine.begin() as connection:
        connection.exec_driver_sql(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE")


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
