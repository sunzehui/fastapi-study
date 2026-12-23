from fastapi import APIRouter, Depends
from sqlmodel import Session, select

from ..core.database import get_session
from ..model.assistant import KnowledgeAssistant
from .registry import list_agents

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.get("")
def agents(db: Session = Depends(get_session)):
    rows = db.exec(select(KnowledgeAssistant).order_by(KnowledgeAssistant.label)).all()
    return [
        {"name": agent.name, "label": agent.label, "description": agent.description}
        for agent in list_agents()
    ] + [
        {"name": row.id, "label": row.label, "bases": row.bases,
         "description": "仅检索：" + "、".join(row.bases)}
        for row in rows
    ]
