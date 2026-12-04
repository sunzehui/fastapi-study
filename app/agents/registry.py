from .base import Agent
from .general.agent import GenericAgent
from .ledger.agent import LedgerAgent

DEFAULT_AGENT = "ledger"

_AGENTS: dict[str, Agent] = {
    agent.name: agent for agent in (LedgerAgent(), GenericAgent())
}


def get_agent(name: str | None = None) -> Agent:
    key = name or DEFAULT_AGENT
    agent = _AGENTS.get(key)
    if agent is None:
        raise ValueError(f"未知的 agent：{key}")
    return agent


def list_agents() -> list[Agent]:
    return list(_AGENTS.values())
