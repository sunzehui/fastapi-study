from fastapi import APIRouter, HTTPException
from openai.types.chat import ChatCompletionMessageParam

from fastapi.responses import StreamingResponse

from pydantic import BaseModel
from ..service.llm import chat_completion, event_generator

router = APIRouter(
    prefix="/api/chat",
    tags=["chat"],
    responses={404: {"description": "Not found"}},
)


MAX_CONTEXT_CHARS = 2_000_000  # 约 100w token

class ChatRequest(BaseModel):
    q: str
    messages: list[ChatCompletionMessageParam] = []


@router.post("")
def chat(body: ChatRequest):
    # 参数验证
    if(len(body.q) == 0):
        raise HTTPException(status_code=400, detail="未输入任何字符！")
    # 超过 100w token 长度报错
    history_len = sum(len(m.get("content") or "") for m in body.messages
                      if isinstance(m.get("content"), str))
    
    if len(body.q) + history_len > MAX_CONTEXT_CHARS:
        raise HTTPException(status_code=400, detail="超过最大上下文，请开启新对话")
    return chat_completion(
        [
            *body.messages,
            {"role": "user", "content": body.q},
        ]
    )


@router.post("/stream")
async def stream(body: ChatRequest):
  historyMsg = [
        *body.messages,
        {"role": "user", "content": body.q},
    ]
  return StreamingResponse(
    event_generator(historyMsg),
      media_type="text/event-stream",
      headers={
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",  # 关键：禁用 Nginx 缓冲，防止“假卡顿”[reference:5][reference:6]
    }
  )
