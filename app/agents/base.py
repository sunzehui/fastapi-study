from typing import Protocol

from sqlmodel import Session


class Agent(Protocol):
    name: str
    label: str
    description: str

    def system_prompt(self) -> str: ...

    def tool_specs(self) -> list[dict]: ...

    def run_tools(
        self,
        calls: list[dict],
        db: Session,
        *,
        session_id: str,
        content: str | None = None,
        log_id: int | None = None,
        recorder=None,
    ) -> tuple[list[dict], list[dict]]: ...
