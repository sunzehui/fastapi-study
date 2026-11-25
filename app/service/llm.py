from openai import OpenAI
from openai.types.chat import ChatCompletionMessage, ChatCompletionMessageParam

from ..core.config import config

_client = OpenAI(
    api_key=config.api_key,
    base_url=config.base_url,
)


def chat_completion(
    messages: list[ChatCompletionMessageParam],
) -> ChatCompletionMessage:
    response = _client.chat.completions.create(
        model=config.model,
        messages=messages,
        stream=False,
        reasoning_effort="high",
        extra_body={"thinking": {"type": "enabled"}},
    )
    return response.choices[0].message