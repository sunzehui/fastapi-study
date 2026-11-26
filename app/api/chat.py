from fastapi import APIRouter, Depends, HTTPException
from openai.types.chat import ChatCompletionMessageParam

from fastapi.responses import StreamingResponse

from pydantic import BaseModel
from sqlmodel import Session

from ..core.database import get_session, session_scope
from ..model.chat import ChatSession
from ..service.llm import chat_completion, event_generator
from ..service.session import append_message

router = APIRouter(
    prefix="/api/chat",
    tags=["chat"],
    responses={404: {"description": "Not found"}},
)


MAX_CONTEXT_CHARS = 2_000_000  # 约 100w token

class ChatRequest(BaseModel):
    q: str
    messages: list[ChatCompletionMessageParam] = []
    session_id: str


@router.post("")
def chat(body: ChatRequest, db: Session = Depends(get_session)):
    # 参数验证
    if(len(body.q) == 0):
        raise HTTPException(status_code=400, detail="未输入任何字符！")
    # 超过 100w token 长度报错
    history_len = sum(len(m.get("content") or "") for m in body.messages
                      if isinstance(m.get("content"), str))
    
    if len(body.q) + history_len > MAX_CONTEXT_CHARS:
        raise HTTPException(status_code=400, detail="超过最大上下文，请开启新对话")

    chat_session = db.get(ChatSession, body.session_id)
    if chat_session is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    messages = [
        *body.messages,
        {"role": "user", "content": body.q},
    ]
    append_message(db, chat_session, "user", body.q)

    message = chat_completion(messages)

    append_message(db, chat_session, "assistant", message.content or "")
    return message


@router.post("/stream")
async def stream(body: ChatRequest):
  historyMsg = [
        *body.messages,
        {"role": "user", "content": body.q},
    ]
  with session_scope() as db:
      chat_session = db.get(ChatSession, body.session_id)
      if chat_session is None:
          raise HTTPException(status_code=404, detail="会话不存在")
      append_message(db, chat_session, "user", body.q)

  def save_reply(text: str) -> None:
      with session_scope() as db:
          chat_session = db.get(ChatSession, body.session_id)
          if chat_session is None:
              return
          append_message(db, chat_session, "assistant", text)

  return StreamingResponse(
    event_generator(historyMsg, on_finish=save_reply),
      media_type="text/event-stream",
      headers={
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",  # 关键：禁用 Nginx 缓冲，防止“假卡顿”[reference:5][reference:6]
    }
  )
