from .tools import TOOL_SPECS, build_system_prompt, execute_tool_round


class LedgerAgent:
    name = "ledger"
    label = "账本助手"
    description = "进销存记账、查询与改删；写操作会先生成待确认记录"

    def system_prompt(self) -> str:
        return build_system_prompt()

    def tool_specs(self) -> list[dict]:
        return TOOL_SPECS

    def run_tools(
        self,
        calls: list[dict],
        db,
        *,
        session_id: str,
        content: str | None = None,
        log_id: int | None = None,
        recorder=None,
    ) -> tuple[list[dict], list[dict]]:
        return execute_tool_round(
            calls,
            db,
            session_id=session_id,
            content=content,
            log_id=log_id,
            recorder=recorder,
        )
