import json
from datetime import UTC, date, datetime
from decimal import Decimal
from time import perf_counter

from sqlmodel import Session

from . import model as pantry_crud
from ...service.tools import tool_round_messages

QUANTITY_EXP = Decimal("0.001")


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


def item_dict(item) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "quantity": str(item.quantity),
        "unit": item.unit,
        "category": item.category,
        "expires_on": item.expires_on.isoformat() if item.expires_on else None,
        "remark": item.remark,
    }


def _quantity(value) -> Decimal:
    try:
        quantity = Decimal(str(value)).quantize(QUANTITY_EXP)
    except Exception:
        raise ValueError(f"数量不是合法数字：{value!r}") from None
    if quantity < 0:
        raise ValueError("数量不能为负数")
    return quantity


def _text(value, *, default: str = "", max_len: int, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        text = default
    if len(text) > max_len:
        raise ValueError(f"{label}不能超过 {max_len} 个字符")
    return text


def _unit(value) -> str:
    return _text(value, default="个", max_len=pantry_crud.UNIT_MAX_LEN, label="单位")


def _category(value) -> str:
    return _text(
        value,
        default=pantry_crud.CATEGORY_DEFAULT,
        max_len=pantry_crud.CATEGORY_MAX_LEN,
        label="分类",
    )


def _expires_on(value) -> str | None:
    if value in (None, ""):
        return None
    raw = str(value).strip()
    try:
        return date.fromisoformat(raw.split("T", 1)[0]).isoformat()
    except ValueError:
        raise ValueError(f"expires_on 请用 YYYY-MM-DD 格式：{value!r}") from None


def _normalized(values: dict) -> dict:
    payload = {}
    for name, value in values.items():
        if name not in pantry_crud.EDITABLE_FIELDS:
            continue
        if name == "name":
            payload[name] = str(value or "").strip()
        elif name == "quantity":
            payload[name] = str(_quantity(value))
        elif name == "unit":
            payload[name] = _unit(value)
        elif name == "category":
            payload[name] = _category(value)
        elif name == "expires_on":
            payload[name] = _expires_on(value)
        else:
            payload[name] = value
    return payload


def _list(db: Session, args: dict, session_id: str) -> str:
    expiring_before = args.get("expiring_before")
    if expiring_before not in (None, ""):
        expiring_before = date.fromisoformat(str(expiring_before).strip().split("T", 1)[0])
    rows = pantry_crud.list_items(
        db,
        category=args.get("category"),
        name=args.get("name"),
        expiring_before=expiring_before,
        limit=args.get("limit", 50),
        offset=args.get("offset", 0),
    )
    return _dump([item_dict(row) for row in rows])


def _get(db: Session, args: dict, session_id: str) -> str:
    item = pantry_crud.get_item(db, str(args.get("item_id", "")))
    if item is None:
        return _fail("食材不存在")
    return _dump(item_dict(item))


def _create(db: Session, args: dict, session_id: str) -> str:
    rest = dict(args)
    name = str(rest.pop("name", "") or "").strip()
    if not name:
        raise ValueError("name 不能为空")
    quantity = _quantity(rest.pop("quantity", 1))
    unit = _unit(rest.pop("unit", None))
    category = _category(rest.pop("category", None))
    expires_on = _expires_on(rest.pop("expires_on", None))
    payload = _normalized(rest)
    payload.update(
        {
            "name": name,
            "quantity": str(quantity),
            "unit": unit,
            "category": category,
        }
    )
    if expires_on is not None:
        payload["expires_on"] = expires_on
    summary = (
        f"记录食材「{name}」数量 {payload['quantity']} {unit} 分类 {category}"
    )
    if expires_on:
        summary += f" 过期 {expires_on}"
    pending = pantry_crud.create_pending(
        db,
        session_id=session_id,
        action=pantry_crud.ACTION_CREATE,
        payload=payload,
        summary=summary,
    )
    return _awaiting(pending.id, pending.action, summary, item=payload)


def _update(db: Session, args: dict, session_id: str) -> str:
    item = _require_item(db, args)
    payload = _normalized({k: v for k, v in args.items() if k != "item_id"})
    if not payload:
        raise ValueError("没有可修改的字段")
    if "name" in payload and not payload["name"]:
        raise ValueError("name 不能为空")
    changed = "、".join(f"{name}={value}" for name, value in payload.items())
    summary = f"修改食材「{item.name}」：{changed}"
    pending = pantry_crud.create_pending(
        db,
        session_id=session_id,
        action=pantry_crud.ACTION_UPDATE,
        payload={"item_id": item.id, **payload},
        summary=summary,
    )
    return _awaiting(pending.id, pending.action, summary)


def _delete(db: Session, args: dict, session_id: str) -> str:
    item = _require_item(db, args)
    summary = f"删除食材「{item.name}」数量 {item.quantity} {item.unit}"
    pending = pantry_crud.create_pending(
        db,
        session_id=session_id,
        action=pantry_crud.ACTION_DELETE,
        payload={"item_id": item.id},
        summary=summary,
    )
    return _awaiting(pending.id, pending.action, summary)


def _require_item(db: Session, args: dict):
    item = pantry_crud.get_item(db, str(args.get("item_id") or ""))
    if item is None:
        raise ValueError("食材不存在，请先用 pantry_list_items 查到 item_id")
    return item


TOOL_HANDLERS = {
    "pantry_list_items": _list,
    "pantry_get_item": _get,
    "pantry_create_item": _create,
    "pantry_update_item": _update,
    "pantry_delete_item": _delete,
}


def execute_tool(name: str, arguments, db: Session, *, session_id: str = "") -> str:
    """执行一个 pantry 工具，返回值始终是可解析的 JSON 字符串"""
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


EXPIRES_SCHEMA = {
    "type": "string",
    "description": "过期日期，YYYY-MM-DD；用户没提供时，根据食材种类和常见保质期估算一个合理日期，不要省略",
}

TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "pantry_create_item",
            "description": (
                "记录一种食材。不会直接写入，只会生成待确认记录并把 summary 返回给你；"
                "用户需要在页面上点击确认才会真正保存。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "食材名称，如鸡蛋、西红柿"},
                    "quantity": {"type": "number", "description": "数量，默认 1"},
                    "unit": {"type": "string", "description": "单位，如个、克、瓶，默认 个"},
                    "category": {
                        "type": "string",
                        "description": "分类，如蔬菜、肉类、蛋奶、调料、主食、其他，默认 其他",
                    },
                    "expires_on": EXPIRES_SCHEMA,
                    "remark": {"type": "string", "description": "备注"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pantry_list_items",
            "description": "查询食材库存，按过期时间从近到远排列。需要 item_id 时用它查，不要编造。",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "按名称模糊匹配"},
                    "category": {"type": "string", "description": "按分类筛选"},
                    "expiring_before": {
                        "type": "string",
                        "description": "只返回该日期及之前过期的食材，YYYY-MM-DD",
                    },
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
            "name": "pantry_get_item",
            "description": "按 item_id 查询单条食材记录。",
            "parameters": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "string", "description": "食材 id"},
                },
                "required": ["item_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pantry_update_item",
            "description": (
                "修改一条食材记录。不会直接写入，只会生成待确认记录；"
                "item_id 必填，其余只传需要变更的字段。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "string", "description": "要修改的食材 id"},
                    "name": {"type": "string"},
                    "quantity": {"type": "number"},
                    "unit": {"type": "string"},
                    "category": {"type": "string"},
                    "expires_on": EXPIRES_SCHEMA,
                    "remark": {"type": "string"},
                },
                "required": ["item_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pantry_delete_item",
            "description": "删除一条食材记录。同样只生成待确认记录，用户确认后才删除。",
            "parameters": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "string", "description": "要删除的食材 id"},
                },
                "required": ["item_id"],
            },
        },
    },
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
        "你是帮助用户管理厨房食材的食谱助手，可以使用食材库工具记录、查询和调整食材。\n"
        f"今天日期是 {day.isoformat()}，用户说“明天”“下周”等相对时间时按此换算成 expires_on。\n"
        "规则：\n"
        "1. 记录、修改、删除食材都要先调用工具；工具只生成待确认记录，不会写库。"
        "把工具返回的 summary 原样复述给用户，说明需要他在页面上点“确认”后才生效，"
        "不要声称已经记好。\n"
        "2. 不知道 item_id 时先调用 pantry_list_items 查询，绝不编造 id。\n"
        "3. 数量、单位、分类等信息从用户的话里提取；没提到的字段用默认值或省略。"
        "用户没说过期时间时，不要省略 expires_on，要根据买的东西（食材种类、是否冷藏、常见保质期）"
        "结合今天日期估算一个合理日期，并在回复里说明这是估算的，用户可以自己修改。\n"
        "4. 可以结合库存给出简单的食材搭配和临期提醒建议；与食材、饮食无关的问题正常回答，不必调用工具。"
    )
