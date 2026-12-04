from fastapi import APIRouter

from .registry import list_agents

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.get("")
def agents():
    return [
        {"name": agent.name, "label": agent.label, "description": agent.description}
        for agent in list_agents()
    ]
