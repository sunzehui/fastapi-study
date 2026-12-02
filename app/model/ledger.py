from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import Numeric, Text
from sqlmodel import Field, Session, SQLModel, select

from .chat import utcnow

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
