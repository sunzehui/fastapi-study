from datetime import date, datetime
from decimal import Decimal
import json
from uuid import uuid4

from sqlalchemy import Numeric, Text
from sqlmodel import Field, Session, SQLModel, select

from ...model.chat import utcnow

QUANTITY = Numeric(18, 3)

CATEGORY_DEFAULT = "其他"
CATEGORY_MAX_LEN = 32
UNIT_MAX_LEN = 16


class PantryItem(SQLModel, table=True):
    __tablename__ = "pantry_item"

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True, max_length=32)
    name: str = Field(index=True)
    quantity: Decimal = Field(default=Decimal("1"), sa_type=QUANTITY)
    unit: str = Field(default="个", max_length=UNIT_MAX_LEN)
    category: str = Field(default=CATEGORY_DEFAULT, index=True, max_length=CATEGORY_MAX_LEN)
    expires_on: date | None = Field(default=None, index=True)
    remark: str | None = Field(default=None, sa_type=Text)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


EDITABLE_FIELDS = frozenset(
    {
        "name",
        "quantity",
        "unit",
        "category",
        "expires_on",
        "remark",
    }
)


ACTION_CREATE = "create"
ACTION_UPDATE = "update"
ACTION_DELETE = "delete"

PENDING = "pending"
APPLIED = "applied"
CANCELLED = "cancelled"


class PantryPending(SQLModel, table=True):
    """写操作先记在这里，用户确认后才真正写入"""

    __tablename__ = "pantry_pending"

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True, max_length=32)
    session_id: str = Field(index=True, max_length=32)
    action: str = Field(index=True)
    summary: str = Field(default="", sa_type=Text)
    payload: str = Field(sa_type=Text)
    status: str = Field(default=PENDING, index=True)
    created_at: datetime = Field(default_factory=utcnow)


def create_item(
    db: Session,
    *,
    name: str,
    quantity: Decimal = Decimal("1"),
    unit: str = "个",
    category: str = CATEGORY_DEFAULT,
    expires_on: date | None = None,
    remark: str | None = None,
) -> PantryItem:
    item = PantryItem(
        name=name,
        quantity=quantity,
        unit=unit,
        category=category,
        expires_on=expires_on,
        remark=remark,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def list_items(
    db: Session,
    *,
    category: str | None = None,
    name: str | None = None,
    expiring_before: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[PantryItem]:
    stmt = select(PantryItem)
    if category:
        stmt = stmt.where(PantryItem.category == category)
    if name:
        stmt = stmt.where(PantryItem.name.contains(name))
    if expiring_before:
        stmt = stmt.where(
            PantryItem.expires_on.is_not(None),
            PantryItem.expires_on <= expiring_before,
        )
    stmt = stmt.order_by(PantryItem.expires_on.asc().nulls_last(), PantryItem.created_at.desc(), PantryItem.id.desc())
    return list(db.exec(stmt.offset(offset).limit(limit)).all())


def get_item(db: Session, item_id: str) -> PantryItem | None:
    return db.get(PantryItem, item_id)


def update_item(db: Session, item_id: str, values: dict) -> PantryItem | None:
    item = db.get(PantryItem, item_id)
    if item is None:
        return None
    for name, value in values.items():
        if name in EDITABLE_FIELDS:
            setattr(item, name, value)
    item.updated_at = utcnow()
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def delete_item(db: Session, item_id: str) -> bool:
    item = db.get(PantryItem, item_id)
    if item is None:
        return False
    db.delete(item)
    db.commit()
    return True


def create_pending(
    db: Session,
    *,
    session_id: str,
    action: str,
    payload: dict,
    summary: str = "",
) -> PantryPending:
    pending = PantryPending(
        session_id=session_id,
        action=action,
        summary=summary,
        payload=json.dumps(payload, ensure_ascii=False),
    )
    db.add(pending)
    db.commit()
    db.refresh(pending)
    return pending


def get_pending(db: Session, pending_id: str) -> PantryPending | None:
    return db.get(PantryPending, pending_id)


def _payload_values(data: dict) -> dict:
    values = {}
    for name, value in data.items():
        if name == "item_id":
            continue
        if name == "quantity":
            values[name] = Decimal(str(value))
        elif name == "expires_on":
            values[name] = date.fromisoformat(str(value)) if value else None
        else:
            values[name] = value
    return values


def apply_pending(db: Session, pending: PantryPending) -> PantryItem | None:
    """把待确认记录真正写入食材库；payload 里只存 create/update 的字段"""
    if pending.status != PENDING:
        raise ValueError("该待确认记录已处理")
    data = json.loads(pending.payload)
    item_id = str(data.get("item_id") or "")

    if pending.action == ACTION_CREATE:
        item = create_item(db, **_payload_values(data))
    elif pending.action == ACTION_UPDATE:
        item = update_item(db, item_id, _payload_values(data))
        if item is None:
            raise ValueError("要修改的食材已不存在")
    else:
        if not delete_item(db, item_id):
            raise ValueError("要删除的食材已不存在")
        item = None

    pending.status = APPLIED
    db.add(pending)
    db.commit()
    return item


def cancel_pending(db: Session, pending: PantryPending) -> bool:
    if pending.status != PENDING:
        return False
    pending.status = CANCELLED
    db.add(pending)
    db.commit()
    return True
