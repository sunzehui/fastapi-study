from contextlib import contextmanager
from typing import Iterator

from sqlalchemy.engine import make_url
from sqlmodel import Session, SQLModel, create_engine

from app.core.config import config


def validate_database_url(url: str) -> None:
    if make_url(url).drivername != "postgresql+psycopg":
        raise ValueError("DATABASE_URL 必须是 postgresql+psycopg:// 连接串")


validate_database_url(config.database_url)
engine = create_engine(
    config.database_url,
    pool_pre_ping=True,
    connect_args={"options": "-c TimeZone=UTC"},
)


def init_db() -> None:
    from app.model import agent_knowledge, assistant, chat, llm_log  # noqa: F401  建表前需要先导入模型注册元数据
    from app.agents.pantry import model as pantry  # noqa: F401

    SQLModel.metadata.create_all(engine)


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session


@contextmanager
def session_scope() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
