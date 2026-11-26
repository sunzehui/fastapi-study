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


def chat_completion(
    messages: list[ChatCompletionMessageParam],
) -> ChatCompletionMessage:
    response = _client.chat.completions.create(
        messages=messages,
        stream=False,
        **_CHAT_OPTIONS,
    )
    return response.choices[0].message


async def event_generator(
    messages: list,
    on_finish: Callable[[str], None] | None = None,
) -> AsyncGenerator[str, None]:
    """将上游 SSE 流包装为统一的 {"content": ...} 事件"""
    parts: list[str] = []
    try:
        stream = await _async_client.chat.completions.create(
            messages=messages,
            stream=True,
            **_CHAT_OPTIONS,
        )
        async for chunk in stream:
            if not chunk.choices:
                continue
            # 关键：delta.content 可能为 None（如 role 变更或结束事件）
            content = chunk.choices[0].delta.content
            if content:
                parts.append(content)
                payload = json.dumps({"content": content}, ensure_ascii=False)
                yield f"data: {payload}\n\n"
    except Exception as exc:
        payload = json.dumps({"error": str(exc)}, ensure_ascii=False)
        yield f"data: {payload}\n\n"
    else:
        # 只有完整流成功结束才落库
        if on_finish and parts:
            on_finish("".join(parts))

    yield "data: [DONE]\n\n"