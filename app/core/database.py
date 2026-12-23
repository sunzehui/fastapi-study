from contextlib import contextmanager
from typing import Iterator

from sqlmodel import Session, SQLModel, create_engine

from app.core.config import config

engine = create_engine(config.database_url, pool_pre_ping=True)


def init_db() -> None:
    from app.model import assistant, chat, llm_log  # noqa: F401  建表前需要先导入模型注册元数据
    from app.agents.ledger import model as ledger  # noqa: F401

    SQLModel.metadata.create_all(engine)


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session


@contextmanager
def session_scope() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
