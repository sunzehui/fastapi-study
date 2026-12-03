import json
from datetime import UTC, date, datetime
from decimal import Decimal
from time import perf_counter

from sqlmodel import Session

from ..model import ledger as ledger_crud

MONEY_EXP = Decimal("0.01")
QUANTITY_EXP = Decimal("0.001")
DIRECTION_LABELS = {
    ledger_crud.DIRECTION_IN: "进货",
    ledger_crud.DIRECTION_OUT: "销售",
}


def _dump(payload) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


def _fail(message: str) -> str:
    return _dump({"error": message})


def _awaiting(pending_id: str, action: str, summary: str, **fields) -> str:
    payload = {
        "status": "awaiting_confirmation",
        "pending_id": pending_id,
        "action": action,
        "summary": summary,
    }
    payload.update({key: value for key, value in fields.items() if value is not None})
    return _dump(payload)


def entry_dict(entry) -> dict:
    return {
        "id": entry.id,
        "product_name": entry.product_name,
        "direction": entry.direction,
        "quantity": str(entry.quantity),
        "unit_price": str(entry.unit_price),
        "amount": str(entry.amount),
        "occurred_at": entry.occurred_at.isoformat(),
        "remark": entry.remark,
    }


def _money(value) -> Decimal:
    try:
        return Decimal(str(value)).quantize(MONEY_EXP)
    except Exception:
        raise ValueError(f"金额不是合法数字：{value!r}") from None


def _quantity(value) -> Decimal:
    try:
        return Decimal(str(value)).quantize(QUANTITY_EXP)
    except Exception:
        raise ValueError(f"数量不是合法数字：{value!r}") from None


def _direction(value) -> str:
    direction = str(value if value not in (None, "") else ledger_crud.DIRECTION_IN)
    if direction not in DIRECTION_LABELS:
        raise ValueError(f"direction 只能是 in 或 out，收到：{direction}")
    return direction


def _occurred_at(value) -> str:
    if value in (None, ""):
        return datetime.now(UTC).isoformat()
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        raise ValueError(f"occurred_at 请用 ISO 格式，例如 2026-12-01：{value!r}") from None
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)).isoformat()


def _normalized(values: dict) -> dict:
    payload = {}
    for name, value in values.items():
        if name not in ledger_crud.EDITABLE_FIELDS:
            continue
        if name == "product_name":
            payload[name] = str(value or "").strip()
        elif name == "direction":
            payload[name] = _direction(value)
        elif name == "quantity":
            payload[name] = str(_quantity(value))
        elif name in ("unit_price", "amount"):
            payload[name] = str(_money(value))
        elif name == "occurred_at":
            payload[name] = _occurred_at(value)
        else:
            payload[name] = value
    return payload


def _list(db: Session, args: dict, session_id: str) -> str:
    rows = ledger_crud.list_entries(
        db,
        direction=args.get("direction"),
        product_name=args.get("product_name"),
        limit=args.get("limit", 50),
        offset=args.get("offset", 0),
    )
    return _dump([entry_dict(row) for row in rows])


def _get(db: Session, args: dict, session_id: str) -> str:
    entry = ledger_crud.get_entry(db, str(args.get("entry_id", "")))
    if entry is None:
        return _fail("账目不存在")
    return _dump(entry_dict(entry))


def _create(db: Session, args: dict, session_id: str) -> str:
    rest = dict(args)
    product_name = str(rest.pop("product_name", "") or "").strip()
    if not product_name:
        raise ValueError("product_name 不能为空")
    quantity = _quantity(rest.pop("quantity", 1))
    unit_price = _money(rest.pop("unit_price", 0))
    raw_amount = rest.pop("amount", None)
    expected = _money(quantity * unit_price)
    warning = None
    if raw_amount is None:
        amount = expected
    else:
        amount = _money(raw_amount)
        if unit_price and amount != expected:
            warning = f"金额 {amount} 与数量×单价 {expected} 不一致，已按你给的金额记录"
    payload = _normalized(rest)
    payload.update(
        {
            "product_name": product_name,
            "direction": _direction(args.get("direction")),
            "quantity": str(quantity),
            "unit_price": str(unit_price),
            "amount": str(amount),
            "occurred_at": _occurred_at(args.get("occurred_at")),
        }
    )
    label = DIRECTION_LABELS[payload["direction"]]
    summary = (
        f"{label}「{product_name}」数量 {payload['quantity']} "
        f"单价 {payload['unit_price']} 金额 {payload['amount']}"
    )
    pending = ledger_crud.create_pending(
        db,
        session_id=session_id,
        action=ledger_crud.ACTION_CREATE,
        payload=payload,
        summary=summary,
    )
    return _awaiting(pending.id, pending.action, summary, amount=payload["amount"], warning=warning)


def _update(db: Session, args: dict, session_id: str) -> str:
    entry = _require_entry(db, args)
    payload = _normalized({k: v for k, v in args.items() if k != "entry_id"})
    if not payload:
        raise ValueError("没有可修改的字段")
    if "product_name" in payload and not payload["product_name"]:
        raise ValueError("product_name 不能为空")
    changed = "、".join(f"{name}={value}" for name, value in payload.items())
    summary = f"修改「{entry.product_name}」：{changed}"
    pending = ledger_crud.create_pending(
        db,
        session_id=session_id,
        action=ledger_crud.ACTION_UPDATE,
        payload={"entry_id": entry.id, **payload},
        summary=summary,
    )
    return _awaiting(pending.id, pending.action, summary)


def _delete(db: Session, args: dict, session_id: str) -> str:
    entry = _require_entry(db, args)
    summary = f"删除「{entry.product_name}」金额 {entry.amount}"
    pending = ledger_crud.create_pending(
        db,
        session_id=session_id,
        action=ledger_crud.ACTION_DELETE,
        payload={"entry_id": entry.id},
        summary=summary,
    )
    return _awaiting(pending.id, pending.action, summary)


def _require_entry(db: Session, args: dict):
    entry = ledger_crud.get_entry(db, str(args.get("entry_id") or ""))
    if entry is None:
        raise ValueError("账目不存在，请先用 ledger_list_entries 查到 entry_id")
    return entry


TOOL_HANDLERS = {
    "ledger_list_entries": _list,
    "ledger_get_entry": _get,
    "ledger_create_entry": _create,
    "ledger_update_entry": _update,
    "ledger_delete_entry": _delete,
}


def execute_tool(name: str, arguments, db: Session, *, session_id: str = "") -> str:
    """执行一个 ledger 工具，返回值始终是可解析的 JSON 字符串"""
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
    except (json.JSONDecodeError, TypeError, ValueError):
        return _fail("arguments 不是合法的 JSON 对象")
    if not isinstance(args, dict):
        return _fail("arguments 不是合法的 JSON 对象")
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        return _fail(f"未知工具：{name}")
    try:
        return handler(db, args, session_id)
    except Exception as exc:
        return _fail(str(exc))


DIRECTION_SCHEMA = {
    "type": "string",
    "enum": [ledger_crud.DIRECTION_IN, ledger_crud.DIRECTION_OUT],
    "description": "in=进货/收入，out=销售/支出，默认 in",
}
OCCURRED_SCHEMA = {
    "type": "string",
    "description": "发生时间，ISO 格式如 2026-12-01 或 2026-12-01T14:30:00；省略则用当前时间",
}

TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "ledger_create_entry",
            "description": (
                "记一笔进销存账目。不会直接入账，只会生成待确认记录并把 summary 返回给你；"
                "用户需要在页面上点击确认才会真正写入。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "product_name": {"type": "string", "description": "商品或项目名称"},
                    "direction": DIRECTION_SCHEMA,
                    "quantity": {"type": "number", "description": "数量，默认 1"},
                    "unit_price": {"type": "number", "description": "单价"},
                    "amount": {
                        "type": "number",
                        "description": "总金额；省略时按数量×单价计算",
                    },
                    "occurred_at": OCCURRED_SCHEMA,
                    "remark": {"type": "string", "description": "备注"},
                },
                "required": ["product_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ledger_list_entries",
            "description": "按发生时间倒序查询账目。需要 entry_id 时用它查，不要编造。",
            "parameters": {
                "type": "object",
                "properties": {
                    "direction": DIRECTION_SCHEMA,
                    "product_name": {"type": "string", "description": "按名称模糊匹配"},
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 200,
                        "description": "返回条数，默认 50",
                    },
                    "offset": {"type": "integer", "minimum": 0, "description": "跳过条数"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ledger_get_entry",
            "description": "按 entry_id 查询单条账目。",
            "parameters": {
                "type": "object",
                "properties": {
                    "entry_id": {"type": "string", "description": "账目 id"},
                },
                "required": ["entry_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ledger_update_entry",
            "description": (
                "修改一条账目。不会直接改库，只会生成待确认记录；"
                "entry_id 必填，其余只传需要变更的字段。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "entry_id": {"type": "string", "description": "要修改的账目 id"},
                    "product_name": {"type": "string"},
                    "direction": DIRECTION_SCHEMA,
                    "quantity": {"type": "number"},
                    "unit_price": {"type": "number"},
                    "amount": {"type": "number"},
                    "occurred_at": OCCURRED_SCHEMA,
                    "remark": {"type": "string"},
                },
                "required": ["entry_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ledger_delete_entry",
            "description": "删除一条账目。同样只生成待确认记录，用户确认后才删除。",
            "parameters": {
                "type": "object",
                "properties": {
                    "entry_id": {"type": "string", "description": "要删除的账目 id"},
                },
                "required": ["entry_id"],
            },
        },
    },
]


def normalize_tool_calls(calls) -> list[dict]:
    """把上游返回的 tool_calls 归一成可直接回填的字典"""
    return [
        {
            "id": call.id,
            "type": "function",
            "function": {
                "name": call.function.name,
                "arguments": call.function.arguments,
            },
        }
        for call in calls or []
    ]


def tool_round_messages(
    tool_calls: list[dict],
    results: list[tuple[str, str]],
    content: str | None = None,
) -> list[dict]:
    """一轮工具调用对应的 assistant + tool 消息"""
    return [
        {"role": "assistant", "content": content, "tool_calls": tool_calls},
        *[{"role": "tool", "tool_call_id": call_id, "content": output} for call_id, output in results],
    ]


def execute_tool_round(
    tool_calls: list[dict],
    db: Session,
    *,
    session_id: str,
    content: str | None = None,
    log_id: int | None = None,
    recorder=None,
) -> tuple[list[dict], list[dict]]:
    """执行一轮工具，返回 (回填给模型的消息, 待确认列表)"""
    results: list[tuple[str, str]] = []
    pending: list[dict] = []
    for call in tool_calls:
        started = perf_counter()
        output = execute_tool(
            call["function"]["name"], call["function"]["arguments"], db, session_id=session_id
        )
        duration_ms = int((perf_counter() - started) * 1000)
        parsed = json.loads(output)
        if recorder is not None and log_id is not None:
            status = "error" if isinstance(parsed, dict) and parsed.get("error") else "success"
            recorder.record_tool_result(
                log_id,
                call["id"],
                result=output,
                status=status,
                duration_ms=duration_ms,
            )
        if isinstance(parsed, dict) and parsed.get("status") == "awaiting_confirmation":
            pending.append(parsed)
        results.append((call["id"], output))
    return tool_round_messages(tool_calls, results, content), pending


def build_system_prompt(today: date | None = None) -> str:
    day = today or date.today()
    return (
        "你是帮助用户记进销存账的助手，可以使用账本工具。\n"
        f"今天日期是 {day.isoformat()}，用户说“昨天”“上周三”等相对时间时按此换算成 occurred_at。\n"
        "规则：\n"
        "1. 入账、改账、删账都要先调用工具；工具只生成待确认记录，不会写库。"
        "把工具返回的 summary 原样复述给用户，说明需要他在页面上点“确认”后才生效，"
        "不要声称已经记好。\n"
        "2. 不知道 entry_id 时先调用 ledger_list_entries 查询，绝不编造 id。\n"
        "3. 合计、找零等算术交给工具，不要自己心算后写进金额。\n"
        "4. 与记账无关的问题正常回答，不必调用工具。"
    )
