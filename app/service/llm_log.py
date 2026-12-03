import json
from contextlib import nullcontext
from typing import ContextManager

from ..core.config import config
from ..core.database import session_scope
from ..model import llm_log as crud


class CallRecorder:
    """记录每次上游 LLM 调用；任何写库失败都吞掉，绝不影响对话。"""

    def __init__(self, *, turn_id: str, session_id: str, endpoint: str, db=None):
        self.turn_id = turn_id
        self.session_id = session_id
        self.endpoint = endpoint
        self.db = db  # 同步端点复用请求会话；流式给 None，自己开短会话

    def _scope(self) -> ContextManager:
        return nullcontext(self.db) if self.db is not None else session_scope()

    def record_response(
        self,
        *,
        round: int,
        messages: list,
        content: str | None,
        tool_calls: list[dict],
        usage,
        duration_ms: int,
        status: str = "success",
        error: str | None = None,
    ) -> int | None:
        try:
            payload = json.dumps(messages, ensure_ascii=False, default=str)
            with self._scope() as db:
                log = crud.create_call_log(
                    db,
                    turn_id=self.turn_id,
                    session_id=self.session_id,
                    endpoint=self.endpoint,
                    round=round,
                    model=config.model,
                    request_messages=payload,
                    response_content=content,
                    status=status,
                    error=error,
                    prompt_tokens=getattr(usage, "prompt_tokens", None),
                    completion_tokens=getattr(usage, "completion_tokens", None),
                    total_tokens=getattr(usage, "total_tokens", None),
                    duration_ms=duration_ms,
                    tool_calls=tool_calls if status == "success" else [],
                )
                return log.id
        except Exception as exc:  # 日志 best-effort，不能影响主流程
            print(f"[llm-log] 记录调用失败：{exc}")
            return None

    def record_tool_result(
        self,
        log_id: int | None,
        tool_call_id: str,
        *,
        result: str,
        status: str,
        duration_ms: int,
    ) -> None:
        if log_id is None:
            return
        try:
            with self._scope() as db:
                crud.finish_tool(
                    db,
                    log_id,
                    tool_call_id,
                    result=result,
                    status=status,
                    duration_ms=duration_ms,
                )
        except Exception as exc:
            print(f"[llm-log] 记录工具结果失败：{exc}")
