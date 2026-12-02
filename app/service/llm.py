from openai import AsyncOpenAI, OpenAI

from typing import AsyncGenerator
import json
from collections.abc import Callable
from openai.types.chat import ChatCompletionMessage, ChatCompletionMessageParam

from ..core.config import config

_client = OpenAI(
    api_key=config.api_key,
    base_url=config.base_url,
)

_async_client = AsyncOpenAI(
    api_key=config.api_key,
    base_url=config.base_url,
)

_CHAT_OPTIONS = {
    "model": config.model,
    "reasoning_effort": "high",
    "extra_body": {"thinking": {"type": "enabled"}},
}

MAX_TOOL_ROUNDS = 5


def chat_completion(
    messages: list[ChatCompletionMessageParam],
    tools: list[dict] | None = None,
) -> ChatCompletionMessage:
    options = dict(_CHAT_OPTIONS)
    if tools:
        options["tools"] = tools
        options["tool_choice"] = "auto"
    response = _client.chat.completions.create(
        messages=messages,
        stream=False,
        **options,
    )
    return response.choices[0].message


def _event(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _stream_round(
    messages: list, options: dict
) -> AsyncGenerator[tuple[str, object], None]:
    """跑一轮流式请求：逐段产出 ("content", text)，收尾产出 ("calls", tool_calls)"""
    calls: dict[int, dict] = {}
    stream = await _async_client.chat.completions.create(
        messages=messages, stream=True, **options
    )
    async for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        if delta.content:
            yield "content", delta.content
        for fragment in delta.tool_calls or []:
            slot = calls.setdefault(
                fragment.index,
                {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
            )
            if fragment.id:
                slot["id"] = fragment.id
            if fragment.function:
                slot["function"]["name"] += fragment.function.name or ""
                slot["function"]["arguments"] += fragment.function.arguments or ""
    yield "calls", [calls[index] for index in sorted(calls)]


async def event_generator(
    messages: list,
    on_finish: Callable[[str], None] | None = None,
    tools: list[dict] | None = None,
    run_tools: Callable[[list[dict], str | None], tuple[list[dict], list[dict]]] | None = None,
) -> AsyncGenerator[str, None]:
    """将上游 SSE 流包装为统一的 {"content": ...} 事件，需要确认的写操作额外产出 {"pending": ...}"""
    history = list(messages)
    parts: list[str] = []
    try:
        rounds = 0
        while True:
            options = dict(_CHAT_OPTIONS)
            if tools and rounds < MAX_TOOL_ROUNDS:
                options["tools"] = tools
                options["tool_choice"] = "auto"
            calls: list[dict] = []
            parts = []
            async for kind, payload in _stream_round(history, options):
                if kind == "content":
                    parts.append(payload)
                    yield _event({"content": payload})
                else:
                    calls = payload
            if not calls or run_tools is None or rounds >= MAX_TOOL_ROUNDS:
                break
            appended, pending = run_tools(calls, "".join(parts) or None)
            for item in pending:
                yield _event({"pending": item})
            history = [*history, *appended]
            rounds += 1
    except Exception as exc:
        yield _event({"error": str(exc)})
    else:
        # 只有完整流成功结束才落库
        if on_finish and parts:
            on_finish("".join(parts))

    yield "data: [DONE]\n\n"