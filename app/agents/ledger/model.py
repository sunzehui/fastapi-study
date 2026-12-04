from datetime import datetime
from decimal import Decimal
import json
from uuid import uuid4

from sqlalchemy import Numeric, Text
from sqlmodel import Field, Session, SQLModel, select

from ...model.chat import utcnow

MONEY = Numeric(18, 2)
QUANTITY = Numeric(18, 3)

DIRECTION_IN = "in"
DIRECTION_OUT = "out"


class LedgerEntry(SQLModel, table=True):
    __tablename__ = "ledger_entry"

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True, max_length=32)
    product_name: str = Field(index=True)
    direction: str = Field(index=True, default=DIRECTION_IN)
    quantity: Decimal = Field(default=Decimal("1"), sa_type=QUANTITY)
    unit_price: Decimal = Field(default=Decimal("0"), sa_type=MONEY)
    amount: Decimal = Field(sa_type=MONEY)
    occurred_at: datetime = Field(default_factory=utcnow, index=True)
    remark: str | None = Field(default=None, sa_type=Text)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


EDITABLE_FIELDS = frozenset(
    {
        "product_name",
        "direction",
        "quantity",
        "unit_price",
        "amount",
        "occurred_at",
        "remark",
    }
)


ACTION_CREATE = "create"
ACTION_UPDATE = "update"
ACTION_DELETE = "delete"

PENDING = "pending"
APPLIED = "applied"
CANCELLED = "cancelled"


class LedgerPending(SQLModel, table=True):
    """写操作先记在这里，用户确认后才真正入账"""

    __tablename__ = "ledger_pending"

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True, max_length=32)
    session_id: str = Field(index=True, max_length=32)
    action: str = Field(index=True)
    summary: str = Field(default="", sa_type=Text)
    payload: str = Field(sa_type=Text)
    status: str = Field(default=PENDING, index=True)
    created_at: datetime = Field(default_factory=utcnow)


def create_entry(
    db: Session,
    *,
    product_name: str,
    amount: Decimal,
    direction: str = DIRECTION_IN,
    quantity: Decimal = Decimal("1"),
    unit_price: Decimal = Decimal("0"),
    occurred_at: datetime | None = None,
    remark: str | None = None,
) -> LedgerEntry:
    entry = LedgerEntry(
        product_name=product_name,
        direction=direction,
        quantity=quantity,
        unit_price=unit_price,
        amount=amount,
        occurred_at=occurred_at or utcnow(),
        remark=remark,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def list_entries(
    db: Session,
    *,
    direction: str | None = None,
    product_name: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[LedgerEntry]:
    stmt = select(LedgerEntry)
    if direction:
        stmt = stmt.where(LedgerEntry.direction == direction)
    if product_name:
        stmt = stmt.where(LedgerEntry.product_name.contains(product_name))
    stmt = stmt.order_by(LedgerEntry.occurred_at.desc(), LedgerEntry.id.desc())
    return list(db.exec(stmt.offset(offset).limit(limit)).all())


def get_entry(db: Session, entry_id: str) -> LedgerEntry | None:
    return db.get(LedgerEntry, entry_id)


def update_entry(db: Session, entry_id: str, values: dict) -> LedgerEntry | None:
    entry = db.get(LedgerEntry, entry_id)
    if entry is None:
        return None
    for name, value in values.items():
        if name in EDITABLE_FIELDS:
            setattr(entry, name, value)
    entry.updated_at = utcnow()
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def delete_entry(db: Session, entry_id: str) -> bool:
    entry = db.get(LedgerEntry, entry_id)
    if entry is None:
        return False
    db.delete(entry)
    db.commit()
    return True


def create_pending(
    db: Session,
    *,
    session_id: str,
    action: str,
    payload: dict,
    summary: str = "",
) -> LedgerPending:
    pending = LedgerPending(
        session_id=session_id,
        action=action,
        summary=summary,
        payload=json.dumps(payload, ensure_ascii=False),
    )
    db.add(pending)
    db.commit()
    db.refresh(pending)
    return pending


def get_pending(db: Session, pending_id: str) -> LedgerPending | None:
    return db.get(LedgerPending, pending_id)


def _payload_values(data: dict) -> dict:
    values = {}
    for name, value in data.items():
        if name == "entry_id":
            continue
        if name in ("quantity", "unit_price", "amount"):
            values[name] = Decimal(str(value))
        elif name == "occurred_at":
            values[name] = datetime.fromisoformat(str(value))
        else:
            values[name] = value
    return values


def apply_pending(db: Session, pending: LedgerPending) -> LedgerEntry | None:
    """把待确认记录真正写入账本；payload 里只存 create/update 的字段"""
    if pending.status != PENDING:
        raise ValueError("该待确认记录已处理")
    data = json.loads(pending.payload)
    entry_id = str(data.get("entry_id") or "")

    if pending.action == ACTION_CREATE:
        entry = create_entry(db, **_payload_values(data))
    elif pending.action == ACTION_UPDATE:
        entry = update_entry(db, entry_id, _payload_values(data))
        if entry is None:
            raise ValueError("要修改的账目已不存在")
    else:
        if not delete_entry(db, entry_id):
            raise ValueError("要删除的账目已不存在")
        entry = None

    pending.status = APPLIED
    db.add(pending)
    db.commit()
    return entry


def cancel_pending(db: Session, pending: LedgerPending) -> bool:
    if pending.status != PENDING:
        return False
    pending.status = CANCELLED
    db.add(pending)
    db.commit()
    return True
