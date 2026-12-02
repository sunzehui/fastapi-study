from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from ..core.database import get_session
from ..model import ledger as ledger_crud
from ..model.chat import ChatSession
from ..service.session import append_message
from ..service.tools import entry_dict

router = APIRouter(
    prefix="/api/ledger",
    tags=["ledger"],
    responses={404: {"description": "Not found"}},
)


def _require_pending(db: Session, pending_id: str) -> ledger_crud.LedgerPending:
    pending = ledger_crud.get_pending(db, pending_id)
    if pending is None:
        raise HTTPException(status_code=404, detail="待确认记录不存在")
    return pending


def _note(db: Session, pending: ledger_crud.LedgerPending, prefix: str) -> None:
    chat_session = db.get(ChatSession, pending.session_id)
    if chat_session is None:
        return
    append_message(db, chat_session, "assistant", f"{prefix}：{pending.summary}")


@router.post("/pending/{pending_id}/confirm")
def confirm_pending(pending_id: str, db: Session = Depends(get_session)):
    pending = _require_pending(db, pending_id)
    try:
        entry = ledger_crud.apply_pending(db, pending)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    _note(db, pending, "已确认")
    return {
        "status": pending.status,
        "action": pending.action,
        "summary": pending.summary,
        "entry": entry_dict(entry) if entry else None,
    }


@router.post("/pending/{pending_id}/cancel")
def cancel_pending(pending_id: str, db: Session = Depends(get_session)):
    pending = _require_pending(db, pending_id)
    if not ledger_crud.cancel_pending(db, pending):
        raise HTTPException(status_code=409, detail="该待确认记录已处理")
    _note(db, pending, "已取消")
    return {"status": pending.status, "action": pending.action, "summary": pending.summary}
