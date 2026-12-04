"""与具体 agent 无关的工具消息辅助。"""


def normalize_tool_calls(calls) -> list[dict]:
    """把上游返回的 tool_calls 归一成可直接回填的字典"""
    return [
        {
            "id": call.id,
            "type": "function",
            "function": {
                "name": call.function.name,
                "arguments": call.function.arguments,
            },
        }
        for call in calls or []
    ]


def tool_round_messages(
    tool_calls: list[dict],
    results: list[tuple[str, str]],
    content: str | None = None,
) -> list[dict]:
    """一轮工具调用对应的 assistant + tool 消息"""
    return [
        {"role": "assistant", "content": content, "tool_calls": tool_calls},
        *[{"role": "tool", "tool_call_id": call_id, "content": output} for call_id, output in results],
    ]
