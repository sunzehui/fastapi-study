from fastapi import APIRouter, Depends, HTTPException
from openai.types.chat import ChatCompletionMessageParam

from fastapi.responses import StreamingResponse

from pydantic import BaseModel
from sqlmodel import Session

from ..core.database import get_session, session_scope
from ..model.chat import ChatSession
from ..service.llm import MAX_TOOL_ROUNDS, chat_completion, event_generator
from ..service.session import append_message
from ..service.tools import (
    TOOL_SPECS,
    build_system_prompt,
    execute_tool_round,
    normalize_tool_calls,
)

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


def build_messages(body: ChatRequest) -> list[ChatCompletionMessageParam]:
    return [
        {"role": "system", "content": build_system_prompt()},
        *body.messages,
        {"role": "user", "content": body.q},
    ]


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

    messages = build_messages(body)
    append_message(db, chat_session, "user", body.q)

    pending: list[dict] = []
    rounds = 0
    message = chat_completion(messages, TOOL_SPECS)
    calls = normalize_tool_calls(message.tool_calls)
    while calls and rounds < MAX_TOOL_ROUNDS:
        appended, queued = execute_tool_round(calls, db, session_id=body.session_id, content=message.content)
        pending.extend(queued)
        rounds += 1
        messages = [*messages, *appended]
        message = chat_completion(messages, TOOL_SPECS)
        calls = normalize_tool_calls(message.tool_calls)
    if calls:
        # 轮次用尽仍坚持调工具：去掉 tools 再问一次，逼出文字回答
        message = chat_completion(messages)

    reply = message.content or ""
    append_message(db, chat_session, "assistant", reply)
    return {"role": "assistant", "content": reply, "pending": pending}


@router.post("/stream")
async def stream(body: ChatRequest):
  historyMsg = build_messages(body)
  with session_scope() as db:
      chat_session = db.get(ChatSession, body.session_id)
      if chat_session is None:
          raise HTTPException(status_code=404, detail="会话不存在")
      append_message(db, chat_session, "user", body.q)

  def run_tools(calls: list[dict], content: str | None):
      # 生成器在端点返回后才运行，只能自己按需开短会话，别占着连接流式全程
      with session_scope() as db:
          return execute_tool_round(calls, db, session_id=body.session_id, content=content)

  def save_reply(text: str) -> None:
      with session_scope() as db:
          chat_session = db.get(ChatSession, body.session_id)
          if chat_session is None:
              return
          append_message(db, chat_session, "assistant", text)

  return StreamingResponse(
    event_generator(
      historyMsg,
      on_finish=save_reply,
      tools=TOOL_SPECS,
      run_tools=run_tools,
    ),
      media_type="text/event-stream",
      headers={
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",  # 关键：禁用 Nginx 缓冲，防止“假卡顿”[reference:5][reference:6]
    }
  )
