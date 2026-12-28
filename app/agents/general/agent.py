from sqlmodel import Session


class GenericAgent:
    name = "general"
    label = "通用助手"
    logo = "🧭"
    description = "不调用工具，回答一般问题"
    bases = None

    def system_prompt(self) -> str:
        return "你是一个通用 AI 助手。直接回答用户的问题；如果遇到不懂的问题，不要瞎编，直接告诉用户暂不清楚即可"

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
