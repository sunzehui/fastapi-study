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
) -> AsyncGenerator[tuple[str, object]]:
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
                {
                    "id": "",
                    "type": "function",
                    "function": {"name": "", "arguments": ""},
                },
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
    run_tools: Callable[
        [list[dict], str | None, int | None], tuple[list[dict], list[dict]]
    ]
    | None = None,
    recorder=None,
) -> AsyncGenerator[str]:
    """把上游流式响应包装成 SSE 事件流。

    事件依次可能为：{"content": 增量文本}、{"tools": 本轮工具调用及结果}、
    {"pending": 待确认的写操作}、{"error": 错误信息}，最后固定以 [DONE] 结束。
    内部循环执行「请求 -> 执行工具 -> 带着结果再请求」，最多 MAX_TOOL_ROUNDS 轮；
    成功结束才调用 on_finish 落库最终回答，recorder 用于记录每轮调用日志。
    """
    # 拷贝一份，后续每轮往里追加 assistant/tool 消息，不改动调用方的列表
    history = list(messages)
    parts: list[str] = []
    rounds = 0
    round_started = perf_counter()
    try:
        while True:
            options = dict(_CHAT_OPTIONS)
            options["stream_options"] = {"include_usage": True}
            # 轮次用尽后不再下发 tools，逼模型直接给文字回答
            if tools and rounds < MAX_TOOL_ROUNDS:
                options["tools"] = tools
                options["tool_choice"] = "auto"
            calls: list[dict] = []
            # 每轮单独收集文本；on_finish 落库的是最后一轮（即最终回答）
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
                # 返回的 log_id 会传给工具执行，让同一次调用的工具日志挂到这条记录下
                log_id = recorder.record_response(
                    round=rounds,
                    messages=history,
                    content="".join(parts) or None,
                    tool_calls=calls,
                    usage=usage,
                    duration_ms=_elapsed_ms(round_started),
                )
            # 没有工具调用、没提供执行函数或轮次用尽时，流就到此为止
            if not calls or run_tools is None or rounds >= MAX_TOOL_ROUNDS:
                break
            # appended：要追加进 history 的 assistant(tool_calls) 与 tool 结果消息
            # pending：需前端确认后才会执行的写操作
            appended, pending = run_tools(calls, "".join(parts) or None, log_id)
            # 按 tool_call_id 把结果对应回每个调用，供前端逐个展示
            results = {
                item.get("tool_call_id"): item.get("content")
                for item in appended
                if item.get("role") == "tool"
            }
            # 把本轮所有工具调用的入参和结果一次性推给前端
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
            # 每个待确认的写操作单独推一帧，前端逐个弹确认
            for item in pending:
                yield _event({"pending": item})
            history = [*history, *appended]
            rounds += 1
    except Exception as exc:
        if recorder is not None:
            # 流中出错也记一条 error 日志，便于事后排查上游或解析问题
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

    # SSE 结束标记，前端收到后停止等待
    yield "data: [DONE]\n\n"
