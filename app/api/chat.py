from fastapi import APIRouter
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel

from ..service.llm import chat_completion

router = APIRouter(
    prefix="/api/chat",
    tags=["chat"],
    responses={404: {"description": "Not found"}},
)


class ChatRequest(BaseModel):
    q: str
    messages: list[ChatCompletionMessageParam] = []


@router.post("")
def chat(body: ChatRequest):
    return chat_completion(
        [
            *body.messages,
            {"role": "user", "content": body.q},
        ]
    )


@router.get("/stream")
def stream():
    return {"router": "stream"}