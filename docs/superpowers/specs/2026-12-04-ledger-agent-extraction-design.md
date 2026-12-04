# 账本智能体解耦设计

日期：2026-12-04
状态：已确认（用户批准）

## 背景

账本能力目前分散在三处：`app/model/ledger.py`（表 + CRUD + 待确认）、`app/service/tools.py`（工具实现、参数校验、工具 Schema、系统提示词）、`app/api/ledger.py`（确认/取消）。`app/api/chat.py` 直接依赖 `TOOL_SPECS` / `build_system_prompt` / `execute_tool_round`，聊天入口因此和账本强绑定；`app/service/tools.py` 名字是通用的，内容却 100% 属于账本。

本设计把账本收敛成独立领域包，并引入一个轻量的 Agent 契约与注册表：聊天入口只依赖 Agent 接口，账本成为第一个实现，同时新增一个无工具的“通用助手”作为第二个实现，前端可在新建会话时切换。

## 已确认的决策

1. **抽取方式：同仓解耦 + Agent 接口。** 不拆进程、不拆库、不改部署。
2. **入口形态：同一聊天入口 + agent 注册表。** 会话记录自己的 agent，聊天请求体不传 agent。
3. **本次边界：解耦 + 前端 agent 切换。** 账本工具能力、提示词、待确认流程保持原样；新增一个通用助手以让切换器有意义。
4. **历史兼容：默认 agent = `ledger`。** 现有会话与未指定 agent 的新会话行为不变。
5. **切换时机：只在新建会话时可选。** 打开历史会话时展示并锁定该会话的 agent，避免中途切换导致历史工具语义错乱。
6. **URL 不变。** 待确认接口仍是 `/api/ledger/pending/{id}/confirm|cancel`，前端和既有测试无需改地址。

## 目标结构

```
app/agents/
  __init__.py
  base.py        # Agent 协议
  registry.py    # 注册表、get_agent()、DEFAULT_AGENT
  generic.py     # 通用助手（无工具）
  api.py         # GET /api/agents
app/ledger/
  __init__.py
  model.py       # 原 app/model/ledger.py：表、常量、CRUD、pending
  tools.py       # 原 app/service/tools.py 的账本部分：handler、Schema、校验、entry_dict、
                 # execute_tool_round、build_system_prompt
  agent.py       # LedgerAgent
  api.py         # 原 app/api/ledger.py
```

删除 `app/model/ledger.py`、`app/api/ledger.py`；`app/service/tools.py` 只保留与账本无关的通用辅助（`normalize_tool_calls`、`tool_round_messages`），供聊天入口与账本工具轮共用，避免聊天层反转依赖账本包。

`app/core/database.py` 的 `init_db()` 改为导入 `app.ledger.model` 注册表元数据；`app/main.py` 改为注册 `app.ledger.api.router` 与 `app.agents.api.router`。

## Agent 契约

```python
class Agent(Protocol):
    name: str
    label: str
    description: str

    def system_prompt(self) -> str: ...
    def tool_specs(self) -> list[dict]: ...
    def run_tools(
        self, calls, db, *, session_id, content=None, log_id=None, recorder=None
    ) -> tuple[list[dict], list[dict]]: ...
```

- `run_tools` 返回 `(回填给模型的消息, 待确认列表)`，与现有 `execute_tool_round` 语义一致。
- `LedgerAgent`：`name="ledger"`，`label="账本助手"`，直接委托 `build_system_prompt()`、`TOOL_SPECS`、`execute_tool_round()`。
- `GenericAgent`：`name="general"`，`label="通用助手"`，`tool_specs()` 返回 `[]`，`run_tools()` 返回 `([], [])`；提示词说明它不具备记账工具。
- 注册表 `AGENTS` 按 `name` 建索引，`DEFAULT_AGENT = "ledger"`；`get_agent(name | None)` 取默认值，未知名称抛 `ValueError`。

## 接口变更

### `GET /api/agents`

返回 `[{"name", "label", "description"}]`，前端切换器以此为准，不在 JS 里硬编码。

### `POST /api/sessions`

- 请求体可选 `{"agent": "ledger"}`，缺省 `ledger`。
- 用注册表校验，未知 agent 返回 400。
- 响应补充 `agent` 与 `agent_label`。

### `GET /api/sessions` / `GET /api/sessions/{id}`

- `SessionPublic` 增加 `agent`、`agent_label`。
- 详情仍返回原有消息列表，结构不变。

### `POST /api/chat` 与 `POST /api/chat/stream`

- 请求体结构不变，不新增 agent 参数。
- 先按 `session_id` 取出会话，再 `get_agent(session.agent)`；数据库中出现未知 agent 时返回 400。
- 系统提示词、工具 Schema、工具执行全部改走 agent：`agent.system_prompt()`、`agent.tool_specs()`、`agent.run_tools(...)`。
- 通用助手的 `tool_specs()` 为空，`chat_completion` 与 `event_generator` 现有“tools 为假值就不下发”的逻辑自然生效。
- 轮次用尽后的兜底请求仍以 `tools=None` 再问一次，逻辑不变。
- LLM 日志记录方式不变；本次不给日志表加 agent 列。

### 待确认接口

`/api/ledger/pending/...` 路径、响应、`_note()` 落聊天消息的行为全部不变。确认/取消只可能由账本 agent 产生，但代码路径与会话的 agent 无关。

## 数据模型与迁移

`chat_session` 增加一列：

| 列 | 类型 | 说明 |
| --- | --- | --- |
| `agent` | str(32)，索引，默认 `ledger` | 该会话使用的 agent |

SQLModel 定义：

```python
agent: str = Field(default="ledger", index=True, max_length=32)
```

测试库由 `create_all` 自动建列。现有 MySQL 开发库需要手工执行一次：

```sql
ALTER TABLE chat_session ADD COLUMN agent VARCHAR(32) NOT NULL DEFAULT 'ledger';
CREATE INDEX ix_chat_session_agent ON chat_session (agent);
```

旧数据因默认值自动成为 `ledger`，行为不变。

## 前端

### 顶栏切换器

- `index.html` 在 `.topbar-actions` 内、“响应模式”前增加 `<select id="agent-select">`。
- `chat.js` 启动时 `GET /api/agents` 填充选项；失败时保留空选择器，不阻断聊天。
- 新建对话：选择器可用，默认选中上次使用的 agent（`localStorage` 键 `fastapi-chat.agent.v1`），没有记录时选 `ledger`。
- 打开历史会话：选择器置为该会话的 `agent` 并禁用。
- `startDraft()` 恢复可用并按上次选择回填。
- 首次发送前用 `store.create(selectedAgent)` 建会话；之后的所有请求只带 `session_id`。

### 会话客户端

`sessions.js` 的 `create(agent)` 改为 `POST /api/sessions`，有 agent 时发送 `{agent}`，没有时保持空请求体，兼容现有调用。

## 测试与验收

### 自动化

- 现有 Python 测试仅更新 import 路径（`app.model.ledger` → `app.ledger.model`，`app.service.tools` 的账本符号 → `app.ledger.tools`）。
- 新增 `tests/test_agents_api.py`：
  - `GET /api/agents` 返回 `ledger` 与 `general`。
  - 建会话带 `general` 后，列表/详情返回 `agent` 与 `agent_label`。
  - 未知 agent 建会话返回 400。
  - 通用助手会话不向下游发送 `tools`。
- 新增 `tests/sessions.test.js`：覆盖 `create(agent)` 的请求体与空参兼容。
- 现有 `test_chat.py` 的“发送 TOOL_SPECS 与系统提示词”用例应继续通过，作为 LedgerAgent 行为不变的回归证据。

验收命令：

```bash
uv run pytest
node --test tests/*.test.js
```

### 手工验收

1. 新建会话默认“账本助手”，记一笔账能生成 pending 卡片，确认后写入。
2. 新建会话切到“通用助手”，普通提问不出现工具卡片，对话正常落库。
3. 重开历史会话，选择器显示并锁定该会话的 agent。
4. `/api/agents` 返回两个实现，名称、标签、描述正确。

## 风险与回滚

- **迁移遗漏**：忘记给 MySQL 加列会导致查询报错。spec 已给出 SQL；测试库不受影响。
- **导入遗漏**：移动文件后如有遗漏的旧路径导入，`pytest` 或应用启动会立即报错，可快速发现。
- **行为回归**：账本提示词、工具 Schema、pending 流程不做修改，`test_chat.py` 与账本测试是主要防线。
- **回滚**：恢复三个旧文件的导入即可回到改动前结构；新增的 `chat_session.agent` 列可保留，不影响旧逻辑。
