from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlmodel import Session, select

from ..core.database import get_session
from ..model.agent_knowledge import AgentKnowledgeBound
from ..model.assistant import KnowledgeAssistant
from ..service.knowledge import missing_bases, normalize_bases
from .registry import KNOWLEDGE_AGENT_LOGO, bound_bases, is_builtin_agent, list_agents

router = APIRouter(prefix="/api/agents", tags=["agents"])


class KnowledgeBindInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bases: list[str]


@router.get("")
def agents(db: Session = Depends(get_session)):
    rows = db.exec(select(KnowledgeAssistant).order_by(KnowledgeAssistant.label)).all()
    builtin = []
    for agent in list_agents():
        bases = bound_bases(db, agent.name)
        builtin.append(
            {
                "name": agent.name,
                "label": agent.label,
                "logo": agent.logo,
                "description": agent.description,
                "bases": bases or [],
                "builtin": True,
            }
        )
    return builtin + [
        {
            "name": row.id,
            "label": row.label,
            "logo": KNOWLEDGE_AGENT_LOGO,
            "bases": row.bases,
            "builtin": False,
            "description": "仅检索：" + "、".join(row.bases),
        }
        for row in rows
    ]


@router.put("/{name}/knowledge")
def bind_knowledge(name: str, body: KnowledgeBindInput, db: Session = Depends(get_session)):
    if not is_builtin_agent(name):
        raise HTTPException(404, "助手不存在或不支持绑定知识库")
    try:
        bases = normalize_bases(body.bases)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    if bases:
        try:
            missing = missing_bases(bases)
        except Exception:
            raise HTTPException(503, "无法核对知识库，请稍后重试") from None
        if missing:
            raise HTTPException(404, f"知识库不存在：{'、'.join(missing)}")
    row = db.get(AgentKnowledgeBound, name)
    if row is None:
        row = AgentKnowledgeBound(agent=name, bases=bases)
    else:
        row.bases = bases
    db.add(row)
    db.commit()
    return {"name": name, "bases": bases}
