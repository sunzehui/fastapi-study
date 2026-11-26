from fastapi import APIRouter
from fastapi import HTTPException
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel
from ..service.llm import chat_completion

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


@router.get("/stream")
def stream():
    return {"router": "stream"}
