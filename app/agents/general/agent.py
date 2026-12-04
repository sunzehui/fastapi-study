from sqlmodel import Session


class GenericAgent:
    name = "general"
    label = "通用助手"
    description = "不调用工具，回答一般问题"

    def system_prompt(self) -> str:
        return "你是一个通用 AI 助手。直接回答用户的问题；你不具备记账、查询账本等工具能力。"

    def tool_specs(self) -> list[dict]:
        return []

    def run_tools(
        self,
        calls: list[dict],
        db: Session,
        *,
        session_id: str,
        content: str | None = None,
        log_id: int | None = None,
        recorder=None,
    ) -> tuple[list[dict], list[dict]]:
        return [], []
