from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..agents.registry import list_agents
from ..core.database import get_session
from ..model.assistant import KnowledgeAssistant
from ..service.knowledge import missing_bases, normalize_bases

router = APIRouter(prefix="/api/admin/assistants", tags=["admin"])


class AssistantInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    label: str = Field(min_length=1, max_length=64)
    prompt: str = Field(min_length=1, max_length=8000)
    bases: list[str]

    @field_validator("bases")
    @classmethod
    def validate_bases(cls, names: list[str]) -> list[str]:
        bases = normalize_bases(names)
        if not bases:
            raise ValueError("至少选择一个知识库")
        return bases


def _get(key: str, db: Session) -> KnowledgeAssistant:
    row = db.get(KnowledgeAssistant, key)
    if row is None:
        raise HTTPException(404, "知识助手不存在")
    return row


def _save(body: AssistantInput, db: Session, row: KnowledgeAssistant):
    if any(agent.label == body.label for agent in list_agents()):
        raise HTTPException(409, "该名称已由内置助手使用")
    try:
        missing = missing_bases(body.bases)
    except Exception:
        raise HTTPException(503, "无法核对知识库，请稍后重试") from None
    if missing:
        raise HTTPException(404, f"知识库不存在：{'、'.join(missing)}")
    row.sqlmodel_update(body.model_dump())
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "助手名称已存在，请换一个名称") from None
    db.refresh(row)
    return row


@router.get("")
def assistants(db: Session = Depends(get_session)):
    return db.exec(select(KnowledgeAssistant).order_by(KnowledgeAssistant.label)).all()


@router.post("", status_code=201)
def create(body: AssistantInput, db: Session = Depends(get_session)):
    return _save(body, db, KnowledgeAssistant())


@router.put("/{key}")
def update(key: str, body: AssistantInput, db: Session = Depends(get_session)):
    return _save(body, db, _get(key, db))


@router.delete("/{key}", status_code=204)
def delete(key: str, db: Session = Depends(get_session)):
    db.delete(_get(key, db))
    db.commit()
