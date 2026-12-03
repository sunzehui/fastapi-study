from openai import AsyncOpenAI, OpenAI

from typing import AsyncGenerator
import json
from collections.abc import Callable
from time import perf_counter
from openai.types.chat import ChatCompletion, ChatCompletionMessageParam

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


def _elapsed_ms(started: float) -> int:
    return int((perf_counter() - started) * 1000)


def chat_completion(
    messages: list[ChatCompletionMessageParam],
    tools: list[dict] | None = None,
) -> ChatCompletion:
    options = dict(_CHAT_OPTIONS)
    if tools:
        options["tools"] = tools
        options["tool_choice"] = "auto"
    return _client.chat.completions.create(
        messages=messages,
        stream=False,
        **options,
    )


def _event(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _stream_round(
    messages: list, options: dict
) -> AsyncGenerator[tuple[str, object], None]:
    """跑一轮流式请求：逐段产出 ("content", text)，收尾产出 ("calls", tool_calls) 与 ("usage", usage)"""
    calls: dict[int, dict] = {}
    usage = None
    stream = await _async_client.chat.completions.create(
        messages=messages, stream=True, **options
    )
    async for chunk in stream:
        # usage 块通常 choices 为空，必须在跳过前先取
        chunk_usage = getattr(chunk, "usage", None)
        if chunk_usage is not None:
            usage = chunk_usage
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
    yield "usage", usage


async def event_generator(
    messages: list,
    on_finish: Callable[[str], None] | None = None,
    tools: list[dict] | None = None,
    run_tools: Callable[[list[dict], str | None, int | None], tuple[list[dict], list[dict]]] | None = None,
    recorder=None,
) -> AsyncGenerator[str, None]:
    """将上游 SSE 流包装为统一的 {"content": ...} 事件，需要确认的写操作额外产出 {"pending": ...}"""
    history = list(messages)
    parts: list[str] = []
    rounds = 0
    round_started = perf_counter()
    try:
        while True:
            options = dict(_CHAT_OPTIONS)
            options["stream_options"] = {"include_usage": True}
            if tools and rounds < MAX_TOOL_ROUNDS:
                options["tools"] = tools
                options["tool_choice"] = "auto"
            calls: list[dict] = []
            parts = []
            usage = None
            round_started = perf_counter()
            async for kind, payload in _stream_round(history, options):
                if kind == "content":
                    parts.append(payload)
                    yield _event({"content": payload})
                elif kind == "calls":
                    calls = payload
                else:
                    usage = payload
            log_id = None
            if recorder is not None:
                log_id = recorder.record_response(
                    round=rounds,
                    messages=history,
                    content="".join(parts) or None,
                    tool_calls=calls,
                    usage=usage,
                    duration_ms=_elapsed_ms(round_started),
                )
            if not calls or run_tools is None or rounds >= MAX_TOOL_ROUNDS:
                break
            appended, pending = run_tools(calls, "".join(parts) or None, log_id)
            results = {
                item.get("tool_call_id"): item.get("content")
                for item in appended
                if item.get("role") == "tool"
            }
            yield _event(
                {
                    "tools": [
                        {
                            "id": call["id"],
                            "name": call["function"]["name"],
                            "arguments": call["function"]["arguments"],
                            "result": results.get(call["id"]),
                        }
                        for call in calls
                    ]
                }
            )
            for item in pending:
                yield _event({"pending": item})
            history = [*history, *appended]
            rounds += 1
    except Exception as exc:
        if recorder is not None:
            recorder.record_response(
                round=rounds,
                messages=history,
                content="".join(parts) or None,
                tool_calls=[],
                usage=None,
                duration_ms=_elapsed_ms(round_started),
                status="error",
                error=str(exc),
            )
        yield _event({"error": str(exc)})
    else:
        # 只有完整流成功结束才落库
        if on_finish and parts:
            on_finish("".join(parts))

    yield "data: [DONE]\n\n"
