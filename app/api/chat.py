from time import perf_counter
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel
from sqlmodel import Session

from ..agents.registry import get_agent
from ..core.database import get_session, session_scope
from ..model.chat import ChatSession
from ..service.llm import MAX_TOOL_ROUNDS, chat_completion, event_generator
from ..service.llm_log import CallRecorder
from ..service.session import append_message
from ..service.tools import normalize_tool_calls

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


def build_messages(body: ChatRequest, agent) -> list[ChatCompletionMessageParam]:
    return [
        {"role": "system", "content": agent.system_prompt()},
        *body.messages,
        {"role": "user", "content": body.q},
    ]


def _agent_for(chat_session: ChatSession):
    try:
        return get_agent(chat_session.agent)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


def _elapsed_ms(started: float) -> int:
    return int((perf_counter() - started) * 1000)


def _logged_completion(
    recorder: CallRecorder,
    messages: list,
    tools: list[dict] | None,
    round_index: int,
):
    """执行一次上游请求并落日志，返回 (message, tool_calls, log_id)"""
    started = perf_counter()
    try:
        response = chat_completion(messages, tools)
    except Exception as exc:
        recorder.record_response(
            round=round_index,
            messages=messages,
            content=None,
            tool_calls=[],
            usage=None,
            duration_ms=_elapsed_ms(started),
            status="error",
            error=str(exc),
        )
        raise
    message = response.choices[0].message
    calls = normalize_tool_calls(message.tool_calls)
    log_id = recorder.record_response(
        round=round_index,
        messages=messages,
        content=message.content,
        tool_calls=calls,
        usage=getattr(response, "usage", None),
        duration_ms=_elapsed_ms(started),
    )
    return message, calls, log_id


@router.post("")
def chat(body: ChatRequest, db: Session = Depends(get_session)):
    # 参数验证
    if len(body.q) == 0:
        raise HTTPException(status_code=400, detail="未输入任何字符！")
    # 超过 100w token 长度报错
    history_len = sum(
        len(m.get("content") or "")
        for m in body.messages
        if isinstance(m.get("content"), str)
    )

    if len(body.q) + history_len > MAX_CONTEXT_CHARS:
        raise HTTPException(status_code=400, detail="超过最大上下文，请开启新对话")

    chat_session = db.get(ChatSession, body.session_id)
    if chat_session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    agent = _agent_for(chat_session)

    messages = build_messages(body, agent)
    append_message(db, chat_session, "user", body.q)

    recorder = CallRecorder(
        turn_id=uuid4().hex,
        session_id=body.session_id,
        endpoint="chat",
        db=db,
    )
    pending: list[dict] = []
    rounds = 0
    tools = agent.tool_specs()
    message, calls, log_id = _logged_completion(recorder, messages, tools, rounds)
    while calls and rounds < MAX_TOOL_ROUNDS:
        appended, queued = agent.run_tools(
            calls,
            db,
            session_id=body.session_id,
            content=message.content,
            log_id=log_id,
            recorder=recorder,
        )
        pending.extend(queued)
        rounds += 1
        messages = [*messages, *appended]
        message, calls, log_id = _logged_completion(recorder, messages, tools, rounds)
    if calls:
        # 轮次用尽仍坚持调工具：去掉 tools 再问一次，逼出文字回答
        message, calls, log_id = _logged_completion(recorder, messages, None, rounds)

    reply = message.content or ""
    append_message(db, chat_session, "assistant", reply)
    return {"role": "assistant", "content": reply, "pending": pending}


@router.post("/stream")
async def stream(body: ChatRequest):
    with session_scope() as db:
        chat_session = db.get(ChatSession, body.session_id)
        if chat_session is None:
            raise HTTPException(status_code=404, detail="会话不存在")
        agent = _agent_for(chat_session)
        append_message(db, chat_session, "user", body.q)
    historyMsg = build_messages(body, agent)

    recorder = CallRecorder(
        turn_id=uuid4().hex,
        session_id=body.session_id,
        endpoint="stream",
    )

    def run_tools(calls: list[dict], content: str | None, log_id: int | None):
        # 生成器在端点返回后才运行，只能自己按需开短会话，别占着连接流式全程
        with session_scope() as db:
            return agent.run_tools(
                calls,
                db,
                session_id=body.session_id,
                content=content,
                log_id=log_id,
                recorder=recorder,
            )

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
            tools=agent.tool_specs(),
            run_tools=run_tools,
            recorder=recorder,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # 关键：禁用 Nginx 缓冲，防止“假卡顿”[reference:5][reference:6]
        },
    )
