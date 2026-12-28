from sqlalchemy import JSON
from sqlmodel import Field, SQLModel


class AgentKnowledgeBound(SQLModel, table=True):
    """前台助手绑定的知识库，按内置助手名（pantry/general 等）存档。"""

    __tablename__ = "agent_knowledge_bound"

    agent: str = Field(primary_key=True, max_length=32)
    bases: list[str] = Field(default_factory=list, sa_type=JSON)
