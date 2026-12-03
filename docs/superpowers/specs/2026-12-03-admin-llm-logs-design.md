# Admin 后台与 LLM 调用日志设计

日期：2026-12-03
状态：已确认（用户批准）

## 背景

应用通过 `app/service/llm.py` 访问上游 LLM：同步入口 `POST /api/chat` 调用 `chat_completion()`，流式入口 `POST /api/chat/stream` 经 `event_generator()` / `_stream_round()` 逐轮请求，工具在 `app/service/tools.py` 的 `execute_tool_round()` 中执行。目前没有任何调用记录，出问题只能靠猜，也无法回答“某次请求模型到底调了哪些工具、传了什么参数、拿到什么结果”。

本设计新增一个 `/admin` 后台，把每次上游 LLM 请求落库，并把该次请求里模型的每次工具调用作为明细记录，提供一个可筛选、可下钻的查看页面。

## 已确认的决策

1. **日志粒度：每次上游请求一行 + 工具子表。** 一次用户提问若触发多轮工具，会产生多条上游请求，每条都完整记录；工具调用作为子表行挂在对应请求下。
2. **Admin 范围：列表 + 筛选 + 详情。** 不做统计面板。
3. **不加鉴权。** 与现有会话/账本接口一致，`/admin` 仅本地开发使用。
4. **存储内容：完整。** 记录请求 messages、模型回复、每个工具的 name/arguments/结果，以及模型、token、耗时、状态。
5. **埋点方案：服务层埋点（方案 A）。** 在 `llm.py` 现有调用点完成落库，工具结果在 `execute_tool_round()` 回填；同步与流式统一覆盖。
6. **流式 token：开启采集。** 流式请求带 `stream_options={"include_usage": True}`；拿不到 usage 就留空，不影响主流程。

## 设计原则

- **记日志 best-effort。** 任何日志写库失败都只打印警告并吞掉，绝不能让日志影响对话主流程或把异常抛给用户。
- **不改变对话行为。** 现有 SSE 事件、待确认（pending）流程、消息落库语义保持不变；新增字段/参数一律带默认值。
- **短会话写库。** 流式生成器在响应返回后才运行，日志写入自己用 `session_scope()` 开短会话，不长期占用连接。

## 数据模型

新增 `app/model/llm_log.py`，两张 SQLModel 表。

### `llm_call_log`（一次上游 LLM 请求 = 一行）

| 列 | 类型 | 说明 |
| --- | --- | --- |
| `id` | int 自增主键 | 顺序友好，便于分页 |
| `turn_id` | str(32)，索引 | 一次用户提问生成的 uuid4 hex，把多轮上游调用串成一条链 |
| `session_id` | str(32)，索引 | 所属会话，可为空串 |
| `endpoint` | str(16) | `chat` / `stream` |
| `round` | int，默认 0 | 该轮序号（0 起；轮次用尽后的兜底调用排最后） |
| `model` | str | 实际模型名 |
| `request_messages` | 长文本 | 发给上游的 messages 的 JSON |
| `response_content` | 长文本，可空 | 模型文本回复 |
| `status` | str，索引，默认 `success` | `success` / `error` |
| `error` | 长文本，可空 | 异常信息 |
| `prompt_tokens` | int，可空 | 上游 usage |
| `completion_tokens` | int，可空 | 上游 usage |
| `total_tokens` | int，可空 | 上游 usage |
| `duration_ms` | int，默认 0 | 本次上游调用耗时 |
| `created_at` | datetime，索引 | UTC |

### `llm_tool_call`（模型请求的一次工具 = 一行）

| 列 | 类型 | 说明 |
| --- | --- | --- |
| `id` | int 自增主键 | |
| `log_id` | int，外键 `llm_call_log.id`，索引 | 归属哪次上游调用 |
| `tool_call_id` | str(64) | 上游返回的 id，回填结果用 |
| `name` | str(64)，索引 | 工具名 |
| `arguments` | 长文本 | 模型给的参数原文 |
| `result` | 长文本，可空 | 工具执行结果（JSON 串） |
| `status` | str，默认 `pending` | `pending` / `success` / `error` |
| `duration_ms` | int，可空 | 工具执行耗时 |
| `created_at` | datetime | UTC |

长文本列：MySQL 下用 `Text().with_variant(LONGTEXT, "mysql")`，避免长上下文撑爆 64KB TEXT；SQLite 测试不受影响。

`turn_id` 用于把“一问 → 多轮 LLM → 每轮工具”串成一条链；工具行挂在 `log_id` 下，无需冗余 `turn_id`。

`app/core/database.py` 的 `init_db()` 需导入并注册 `llm_log` 模型。

### 模型层辅助函数（`app/model/llm_log.py`）

- `create_call_log(db, *, turn_id, session_id, endpoint, round, model, request_messages, ...) -> LlmCallLog`
- `add_tool_calls(db, log_id, tool_calls) -> None`（写 `pending` 行）
- `finish_tool_call(db, log_id, tool_call_id, *, result, status, duration_ms) -> None`
- `list_logs(db, filters) -> list` 与 `count_logs(db, filters) -> int`
- `get_log(db, log_id)`、`list_tools(db, log_id)`

## 埋点与数据流

新增 `app/service/llm_log.py`：`CallRecorder(turn_id, session_id, endpoint, *, db=None)`。

- 会话来源：`db` 非空时复用它（同步端点传入 `Depends` 的会话，避免同一请求里两个 Session 共用连接）；`db` 为空时用 `session_scope()` 开短会话（流式生成器场景）。
- `record_response(*, round, messages, content, tool_calls, usage, duration_ms, status="success", error=None) -> int | None`
  - 写 1 行 `llm_call_log` + N 行 `llm_tool_call`（result 空、status=pending），提交后返回 `log_id`。
- `record_tool_result(log_id, tool_call_id, *, result, status, duration_ms) -> None`
  - 按 `(log_id, tool_call_id)` 回填工具行。
- 以上方法整体 `try/except`，失败 `print` 警告并返回 `None`，不抛出。

### 同步链路 `POST /api/chat`（`app/api/chat.py`）

- 端点生成 `turn_id = uuid4().hex`，建 `CallRecorder(..., endpoint="chat", db=db)`（复用请求会话）。
- `chat_completion()` 改为返回完整 response（原返回 `ChatCompletionMessage`）；`chat.py` 取 `response.choices[0].message`，并从 `getattr(response, "usage", None)` 取 token（假响应无 usage 时为 None）。
- 每次上游调用前后计时；调用后 `log_id = recorder.record_response(round=rounds, messages=messages, content=message.content, tool_calls=normalize_tool_calls(message.tool_calls), usage=..., duration_ms=...)`。
- 若存在工具调用：`execute_tool_round(calls, db, session_id=..., content=..., log_id=log_id)` 回填工具结果。
- 轮次用尽后去掉 tools 的兜底 `chat_completion(messages)` 也记一轮（`round=rounds`）。
- 上游抛异常：先 `record_response(status="error", error=str(exc))`，再原样抛出（保持现有 500 行为）。

### 流式链路 `POST /api/chat/stream`（`event_generator`）

- 端点建 recorder，传入 `event_generator(..., recorder=recorder)`。
- 流式选项加 `stream_options={"include_usage": True}`；`_stream_round()` 在 `if not chunk.choices: continue` **之前**用 `getattr(chunk, "usage", None)` 捕获 usage（OpenAI 的 usage 块 `choices` 为空）。
- 每轮 `_stream_round` 收齐 content/calls/usage 后，`event_generator` 调 `recorder.record_response(...)` 得 `log_id`，再 `run_tools(calls, content, log_id)`。
- `run_tools` 回调签名由 `(calls, content)` 扩为 `(calls, content, log_id)`，转发给 `execute_tool_round(..., log_id=log_id)`。
- 异常：在 `except` 中对当前轮 `record_response(status="error", error=str(exc))`，再照旧 yield `{"error": ...}` 事件。

### 工具侧 `execute_tool_round`（`app/service/tools.py`）

- 新增 `log_id: int | None = None` 形参。
- 逐个工具计执行耗时；执行后解析返回 JSON：顶层含 `error` 记为 `error`，否则 `success`（`awaiting_confirmation` 也算 success）。
- 若 `log_id` 非空，调 `record_tool_result(log_id, tool_call_id, result, status, duration_ms)`。
- 返回仍为 `(appended, pending)`，不改现有契约；未传 `log_id` 时行为与旧版一致。

## 接口

新增 `app/api/admin.py`（前缀 `/api/admin`，`tags=["admin"]`），响应模型放 `app/schema/admin.py`（pydantic，风格同 `app/schema/session.py`），在 `app/main.py` 注册路由与 `/admin` 页面。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/admin/llm-logs` | 查询参数 `session_id`(精确)、`model`(模糊)、`status`(精确)、`start`/`end`(created_at 范围，ISO)、`limit`(默认 50，1–200)、`offset`(默认 0)；返回 `{items, total}`，按 `id` 倒序 |
| GET | `/api/admin/llm-logs/{id}` | 详情：全字段 + `request_messages`(解析后的数组) + `tools[{tool_call_id,name,arguments,result,status,duration_ms}]`；不存在 404 |

列表项字段：`id, turn_id, session_id, endpoint, round, model, status, duration_ms, total_tokens, tool_count, created_at`。

`tool_count` 用子表计数。`request_messages` 在详情里 `json.loads` 后返回数组；解析失败时原样返回字符串。

## 前端

- `GET /admin` 返回 `app/templates/admin.html`，加载 `static/admin.css` 与 `static/admin.js`（axios 已在 `static/vendor/`）。
- 顶部筛选栏：会话 id 输入、模型输入、状态下拉（全部/success/error）、起止时间；上/下分页显示 `total`。
- 列表列：时间、会话（截断）、模式、轮次、模型、状态（绿/红）、耗时、token、工具数；点击一行在右侧抽屉展开详情。
- 详情区：请求 messages 按 role 分块展示（JSON 可折叠）、回复内容、错误信息、工具调用表（名称/参数/结果/状态/耗时）。
- 样式复用 `chat.css` 的配色变量，保持观感一致；无鉴权。

## 测试与验收

新增 `tests/test_admin_logs.py`（unittest，复用 `tests/support.py` 的 `test_engine`）：

- 同步带工具：一次提问 → 2 条 log（第 0 轮有工具、第 1 轮终答）；工具行 `name/arguments/result/status=success/duration_ms` 齐全；usage 有值时落 token。
- 流式带工具：`endpoint=stream`，工具结果回填正确。
- 上游异常：log `status=error` + `error`，仅 user 消息落库。
- `turn_id`：同一次请求的多轮一致、跨请求不同。
- Admin 列表：按 session_id/status/model 筛选、分页、倒序、`tool_count` 正确（`total` 与 `items`）。
- Admin 详情：`request_messages` 解析为数组、`tools` 完整、未知 id 404。
- 测试假 client 增加可选 usage 字段（`SimpleNamespace(prompt_tokens=..., completion_tokens=..., total_tokens=...)`）。

`tests/support.py` 的 `reset_db()` 增加清空 `llm_tool_call` 再 `llm_call_log`（先子后父），保证用例隔离。

验收：
- Python 测试全绿，现有 Node 测试不受影响。
- 真实 MySQL 上分别用流式与非流式各发一条会触发工具的提问，打开 `/admin`：能看到多条 log、点开每次调用能看到模型调了哪些工具、参数与结果、token 与耗时；给出库中 `llm_call_log` / `llm_tool_call` 行数证据。

## 不做（YAGNI）

- 鉴权、权限
- 统计面板（今日调用数、错误率、工具分布）
- 日志导出、清理/保留策略
- 逐 chunk 记录（只记每轮最终拼接结果）
- Alembic 迁移（开发期由启动 `create_all` 直接建新表）
