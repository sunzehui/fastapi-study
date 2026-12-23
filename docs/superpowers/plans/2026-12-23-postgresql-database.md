# PostgreSQL 数据库切换 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把应用的同步 SQLModel 数据层彻底从 MySQL 切换到 PostgreSQL，并让后端测试也在真实 PostgreSQL 上运行。

**Architecture:** 保持同步 SQLModel、引擎、会话和业务代码结构不变，仅把驱动换成 `psycopg`、移除 MySQL 专用类型，并固定 PostgreSQL 会话时区为 UTC。测试通过独立的 `TEST_DATABASE_URL` 连接真实 PostgreSQL，启动时建表、每个用例前用 `TRUNCATE ... RESTART IDENTITY CASCADE` 清空并重置序列。应用与测试都预先创建空数据库，不迁移任何旧数据。

**Tech Stack:** Python 3.14、uv、SQLModel、SQLAlchemy 2、psycopg 3（`postgresql+psycopg`）、PostgreSQL 16、pytest / unittest、FastAPI TestClient。

---

**执行前注意：** 仓库中已有与本计划无关的未提交改动（README、多个 app 文件、pyproject.toml、uv.lock、tests/support.py、新增的 assistants/BM25 等文件）。每一步只按下方列出的路径提交，禁止 `git add -A` / `git add .`；如文件同时含无关改动，只暂存本计划涉及的差异或先与用户确认。测试库必须使用一次性数据库；后文示例使用本机已运行的 PostgreSQL 16（管理员角色 `root`，当前环境实际如此），数据库 `fastapi_chat` 和 `fastapi_chat_test` 均为空库且仅用于开发/测试。

## 文件结构

| 文件 | 职责 |
| --- | --- |
| `pyproject.toml` / `uv.lock` | 移除 `pymysql`，加入 `psycopg[binary]` 并重新锁定 |
| `app/model/llm_log.py` | 移除 MySQL `LONGTEXT` 变体，改用原生 `Text`；支持指定 `created_at` 供时间测试 |
| `app/core/database.py` | 校验连接串只接受 PostgreSQL，并固定数据库会话时区为 UTC |
| `tests/db_config.py` | 不连接数据库的测试库 URL 读取与隔离校验 |
| `tests/support.py` | 改用 `TEST_DATABASE_URL` 的 PostgreSQL 引擎，`TRUNCATE ... RESTART IDENTITY CASCADE` 清库 |
| `tests/test_database.py` | 连接串校验与测试库隔离护栏的单元测试 |
| `tests/test_admin_logs.py` / `tests/test_ledger_api.py` | 保留现有断言，补充 PostgreSQL 下的时间验证 |
| `README.md` | 更新 PostgreSQL 连接、空库准备、测试库配置与测试命令 |
| `docs/superpowers/specs/2026-12-23-postgresql-database-design.md` | 已存在，作为设计依据，不改 |

---

### Task 1: 切换依赖、移除 MySQL 适配并校验 PostgreSQL 连接串

**Files:**
- Modify: `pyproject.toml`, `uv.lock`
- Modify: `app/model/llm_log.py`
- Modify: `app/core/database.py`
- Test: `tests/test_database.py`

- [ ] **Step 1: 替换依赖**

```bash
uv remove pymysql
uv add 'psycopg[binary]>=3.3.11'
```

预期：`pyproject.toml` 出现 `"psycopg[binary]>=3.3.11"`，不再有 `pymysql`；`uv.lock` 更新；`psycopg` 与 `psycopg-binary` 已安装到 `.venv`。

- [ ] **Step 2: 写失败测试**

创建 `tests/test_database.py`：

```python
import pytest

from app.core.database import validate_database_url


def test_validate_database_url_accepts_postgresql():
    validate_database_url("postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat")


@pytest.mark.parametrize(
    "url",
    [
        "mysql+pymysql://u:pass@127.0.0.1:3306/fastapi_chat",
        "sqlite:///./app.db",
    ],
)
def test_validate_database_url_rejects_other_backends(url):
    with pytest.raises(ValueError, match="postgresql"):
        validate_database_url(url)
```

- [ ] **Step 3: 运行测试确认失败**

Run: `PYTHONPATH=.:tests DATABASE_URL=postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat uv run --with pytest pytest tests/test_database.py -q`

Expected: FAIL（`ImportError: cannot import name 'validate_database_url'`）。此时 `DATABASE_URL` 环境变量覆盖 `.env` 中的旧 MySQL 连接串，导入配置可正常进行。

- [ ] **Step 4: 移除日志模型的 MySQL 专用类型**

在 `app/model/llm_log.py` 中删除 `from sqlalchemy.dialects.mysql import LONGTEXT`，并让 `_long_text()` 直接返回 PostgreSQL 原生 `Text()`：

```python
def _long_text() -> Text:
    # 长上下文/工具参数可能很大，PostgreSQL 下使用不限长度的 TEXT
    return Text()
```

保留所有字段名、索引、长度、外键和 `sa_type=_long_text()` 的调用不变。

- [ ] **Step 5: 校验数据库连接串并固定 UTC 会话时区**

在 `app/core/database.py` 中加入校验与连接参数：

```python
from sqlalchemy.engine import make_url
from sqlmodel import Session, SQLModel, create_engine

from app.core.config import config


def validate_database_url(url: str) -> None:
    if make_url(url).get_backend_name() != "postgresql":
        raise ValueError("DATABASE_URL 必须是 postgresql+psycopg:// 连接串")


validate_database_url(config.database_url)
engine = create_engine(
    config.database_url,
    pool_pre_ping=True,
    connect_args={"options": "-c TimeZone=UTC"},
)
```

保留原 `init_db()`、`get_session()`、`session_scope()` 实现及建表前的模型导入不变。当前模型使用无时区 `timestamp without time zone` 存储 UTC 时间，固定 PostgreSQL 会话时区为 UTC 后，写入与按时间筛选在任意服务器时区下都保持一致；`connect_args` 的 `options` 参数对 `postgresql+psycopg` 生效。

- [ ] **Step 6: 运行测试确认通过**

Run: `PYTHONPATH=.:tests DATABASE_URL=postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat TEST_DATABASE_URL=postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat_test uv run --with pytest pytest tests/test_database.py -q`

Expected: PASS（3 passed）。

同时确认无 MySQL 方言残留：

Run: `rg -n -i 'pymysql|longtext|sqlalchemy\.dialects\.mysql' app tests pyproject.toml`

Expected: 无匹配。

- [ ] **Step 7: 提交**

```bash
git add pyproject.toml uv.lock app/model/llm_log.py app/core/database.py tests/test_database.py
git commit -m "Switch SQLModel backend to PostgreSQL"
```

### Task 2: 让测试辅助改用真实 PostgreSQL 并安全清库

**Files:**
- Create: `tests/db_config.py`
- Modify: `tests/support.py`
- Modify/Test: `tests/test_database.py`

- [ ] **Step 1: 在测试文件中追加测试库辅助的失败测试**

在 `tests/test_database.py` 末尾追加（导入放在文件顶部，和已有导入合并）：

```python
from db_config import load_test_database_url, validate_test_database_url


def test_load_test_database_url_reads_env_only(monkeypatch):
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+psycopg://u@127.0.0.1:5432/t")

    assert load_test_database_url() == "postgresql+psycopg://u@127.0.0.1:5432/t"


def test_load_test_database_url_requires_env(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="TEST_DATABASE_URL"):
        load_test_database_url()


def test_validate_test_database_url_rejects_non_postgresql():
    with pytest.raises(RuntimeError, match="postgresql"):
        validate_test_database_url("sqlite:///test.db", None)


def test_validate_test_database_url_rejects_same_database_as_application():
    url = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat"

    with pytest.raises(RuntimeError, match="独立"):
        validate_test_database_url(url, url)


def test_validate_test_database_url_accepts_distinct_database():
    app = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat"
    test = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat_test"

    validate_test_database_url(test, app)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `PYTHONPATH=.:tests DATABASE_URL=postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat TEST_DATABASE_URL=postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat_test uv run --with pytest pytest tests/test_database.py -q`

Expected: FAIL（`ModuleNotFoundError: No module named 'db_config'`）。

- [ ] **Step 3: 创建纯配置辅助模块**

创建 `tests/db_config.py`（不导入模型、不创建引擎）：

```python
import os

from sqlalchemy.engine import make_url


def load_test_database_url(app_url: str | None = None) -> str:
    value = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not value:
        raise RuntimeError(
            "缺少 TEST_DATABASE_URL；请提供独立的 PostgreSQL 测试库连接串，例如 "
            "postgresql+psycopg://user:pass@127.0.0.1:5432/app_test"
        )
    validate_test_database_url(value, app_url)
    return value


def _normalized(url):
    return (
        url.get_backend_name(),
        url.host or "",
        url.port or 5432,
        url.database or "",
    )


def validate_test_database_url(test_url: str, app_url: str | None) -> None:
    parsed = make_url(test_url)
    if parsed.get_backend_name() != "postgresql":
        raise RuntimeError(
            "TEST_DATABASE_URL 必须是 postgresql+psycopg:// 连接串"
        )
    if app_url and _normalized(parsed) == _normalized(make_url(app_url)):
        raise RuntimeError(
            "TEST_DATABASE_URL 必须指向与应用 DATABASE_URL 独立的测试数据库"
        )
```

- [ ] **Step 4: 改写 `tests/support.py` 为 PostgreSQL 测试引擎**

整体替换为以下内容（保留原 `make_session`、`stored_messages` 接口；原 `KnowledgeAssistant` 等模型导入已包含在内）：

```python
from sqlalchemy.pool import NullPool
from sqlmodel import Session, SQLModel, create_engine, select

import app.core.database as database
from app.core.config import config
from app.agents.ledger.model import LedgerEntry, LedgerPending
from app.model.assistant import KnowledgeAssistant
from app.model.chat import ChatMessage, ChatSession
from app.model.llm_log import LlmCallLog, LlmToolCall
from db_config import load_test_database_url

TEST_DATABASE_URL = load_test_database_url(config.database_url)
test_engine = create_engine(
    TEST_DATABASE_URL,
    poolclass=NullPool,
    pool_pre_ping=True,
    connect_args={"options": "-c TimeZone=UTC"},
)
database.engine = test_engine
database.init_db()


def reset_db() -> None:
    tables = ", ".join(f'"{name}"' for name in sorted(SQLModel.metadata.tables))
    with test_engine.begin() as connection:
        connection.exec_driver_sql(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE")


def make_session() -> str:
    with Session(test_engine) as session:
        chat_session = ChatSession()
        session.add(chat_session)
        session.commit()
        session.refresh(chat_session)
        return chat_session.id


def stored_messages() -> list[tuple[str, str, str]]:
    with Session(test_engine) as session:
        rows = session.exec(select(ChatMessage).order_by(ChatMessage.id)).all()
    return [(row.session_id, row.role, row.content) for row in rows]
```

说明：`db_config` 从 `tests/` 导入依赖 `PYTHONPATH=.:tests`；测试库目标会与应用 `config.database_url`（`.env` 或进程环境变量）比较，阻止指向运行库；`TRUNCATE` 覆盖所有已注册应用表，配合 `RESTART IDENTITY` 重置自增序列，替代原 SQLite 内存库的隔离方式。

- [ ] **Step 5: 准备空测试库并运行测试**

如本机尚未创建数据库（仅示例，不要对真实数据库执行）：

```bash
/opt/homebrew/opt/postgresql@16/bin/createdb -h 127.0.0.1 -U root fastapi_chat
/opt/homebrew/opt/postgresql@16/bin/createdb -h 127.0.0.1 -U root fastapi_chat_test
```

Run: `PYTHONPATH=.:tests DATABASE_URL=postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat TEST_DATABASE_URL=postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat_test uv run --with pytest pytest tests/test_database.py -q`

Expected: PASS（8 passed）。

再运行一个依赖固定自增 ID 的用例两次：

Run: `PYTHONPATH=.:tests DATABASE_URL=postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat TEST_DATABASE_URL=postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat_test uv run --with pytest pytest tests/test_admin_logs.py::AdminListTest::test_list_returns_items_total_and_tool_count -q`

Expected: 连续两次均 PASS，证明 `TRUNCATE ... RESTART IDENTITY CASCADE` 生效。

- [ ] **Step 6: 提交**

```bash
git add tests/db_config.py tests/support.py tests/test_database.py
git commit -m "Run backend tests against PostgreSQL"
```

### Task 3: 补充 PostgreSQL 下的时间行为测试

**Files:**
- Modify: `app/model/llm_log.py`
- Modify: `tests/test_admin_logs.py`
- Modify: `tests/test_ledger_api.py`

- [ ] **Step 1: 支持显式传入日志创建时间**

在 `app/model/llm_log.py` 的 `create_call_log` 签名中加入可选参数：

```python
    created_at: datetime | None = None,
```

构造 `LlmCallLog` 时设置 `created_at=created_at or utcnow()`（文件已导入 `from .chat import utcnow`）。不传时行为与原来一致。

- [ ] **Step 2: 增加日志按时间筛选测试**

在 `tests/test_admin_logs.py` 顶部补充 `from datetime import UTC, datetime`，在 `AdminListTest` 中加入：

```python
    def test_filters_by_created_at_in_postgresql(self):
        old_id = seed_log(turn_id="old", created_at=datetime(2026, 12, 1, tzinfo=UTC))
        new_id = seed_log(turn_id="new", created_at=datetime(2026, 12, 2, tzinfo=UTC))

        response = client.get(
            "/api/admin/llm-logs",
            params={"start": "2026-12-02T00:00:00", "end": "2026-12-02T23:59:59"},
        )

        self.assertEqual(response.status_code, 200)
        ids = [item["id"] for item in response.json()["items"]]
        self.assertIn(new_id, ids)
        self.assertNotIn(old_id, ids)
```

`seed_log` 会把额外汇总参数 `**values` 直接传给 `crud.create_call_log`，因此 `created_at` 会透传；无需改动 `seed_log`。测试引擎会话时区已在 Task 1/2 固定为 UTC，这里按 UTC 无时区时间比较是确定行为。

- [ ] **Step 3: 增加账本带时区时间的写入测试**

在 `tests/test_ledger_api.py` 的 `PendingConfirmationTest` 中加入：

```python
    def test_confirm_create_preserves_occurred_at_in_postgresql(self):
        queued = self.queue(
            "ledger_create_entry",
            {
                "product_name": "苹果",
                "amount": "15",
                "occurred_at": "2026-12-01T08:30:00+08:00",
            },
        )

        response = self.confirm(queued["pending_id"])

        self.assertEqual(response.status_code, 200)
        entry = self.db.get(LedgerEntry, response.json()["entry"]["id"])
        self.assertEqual(entry.occurred_at.year, 2026)
        self.assertEqual(entry.occurred_at.month, 12)
        self.assertEqual(entry.occurred_at.day, 1)
        self.assertEqual(entry.occurred_at.hour, 0)
        self.assertEqual(entry.occurred_at.minute, 30)
```

模型在 PostgreSQL 下为 `TIMESTAMP WITHOUT TIME ZONE`，应用连接会话时区固定为 UTC，因此 `08:30+08:00` 会存为对应的 UTC 无时区时间 `00:30`。该行为已在本机 PostgreSQL 16 + SQLAlchemy + psycopg 上验证。

- [ ] **Step 4: 运行时间相关测试**

Run: `PYTHONPATH=.:tests DATABASE_URL=postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat TEST_DATABASE_URL=postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat_test uv run --with pytest pytest tests/test_admin_logs.py::AdminListTest tests/test_ledger_api.py -q`

Expected: PASS。若失败，检查 `connect_args` 时区参数和 `datetime` 断言，修复而不是跳过。

- [ ] **Step 5: 提交**

```bash
git add app/model/llm_log.py tests/test_admin_logs.py tests/test_ledger_api.py
git commit -m "Cover PostgreSQL datetime behavior in tests"
```

### Task 4: 更新运行与测试文档

**Files:**
- Modify: `README.md`

- [ ] **Step 1: 更新 README 数据库与测试说明**

把「会话/消息落库（SQLite 或 MySQL）」改为 PostgreSQL（如「PostgreSQL」）。在「快速开始」补充前提：已有 PostgreSQL 服务和空库，应用库与测试库示例：

```sql
CREATE DATABASE fastapi_chat;
CREATE DATABASE fastapi_chat_test;
```

在「配置」表将 `DATABASE_URL` 示例改为：

```text
postgresql+psycopg://user:password@127.0.0.1:5432/fastapi_chat
```

在「测试」章节把后端测试命令改为：

```bash
export TEST_DATABASE_URL='postgresql+psycopg://user:password@127.0.0.1:5432/fastapi_chat_test'
PYTHONPATH=.:tests uv run --with pytest pytest -q
```

补充说明：测试会 `TRUNCATE` 该测试库的全部应用表并重置自增序列，必须使用与应用库独立的测试库，禁止指向需要保留数据的数据库；应用与测试都不迁移旧 MySQL/SQLite 数据。前端测试命令保持 `node --test tests/*.test.js`。不要修改历史 design/plan 文档。

- [ ] **Step 2: 检查文档中当前运行说明**

Run: `rg -n -i 'sqlite|mysql|pymysql' README.md`

Expected: 只出现在历史背景或不支持说明中；配置、快速开始、测试说明不再推荐 SQLite/MySQL。

- [ ] **Step 3: 提交**

```bash
git add README.md
git commit -m "Document PostgreSQL setup and tests"
```

### Task 5: 全量验收与运行库初始化验证

**Files:** 无新增/修改（验证步骤）

- [ ] **Step 1: 同步依赖并检查锁文件**

Run: `uv sync && uv lock --check`

Expected: 成功退出；`.venv/bin/python -c 'from importlib.metadata import version; print(version("psycopg"), version("psycopg-binary"))'` 可输出版本。

- [ ] **Step 2: 在空应用库验证启动建表与重复启动**

确认目标库为空或仅用于本次验证，不要在含数据的库上执行 `DROP`。使用一次性空库或当前空应用库：

```bash
PYTHONPATH=. DATABASE_URL='postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat' API_KEY=x BASE_URL=x MODEL=x .venv/bin/python - <<'PY'
from app.core.database import engine, init_db
from sqlmodel import SQLModel
import app.model.assistant, app.model.chat, app.model.llm_log
import app.agents.ledger.model
init_db()
init_db()
print(sorted(SQLModel.metadata.tables))
with engine.connect() as conn:
    print(conn.exec_driver_sql("select current_database(), current_user, current_setting('TimeZone')").one())
PY
```

Expected: 两次 `init_db()` 不报错；列出 7 张表 `chat_message, chat_session, knowledgeassistant, ledger_entry, ledger_pending, llm_call_log, llm_tool_call`；输出当前库、用户和 `UTC`。

- [ ] **Step 3: 连续两次运行全量后端测试**

Run（执行两次）：

```bash
PYTHONPATH=.:tests DATABASE_URL='postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat' TEST_DATABASE_URL='postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat_test' uv run --with pytest pytest -q
```

Expected: 两次均全部通过。

- [ ] **Step 4: 运行前端回归并核对真实持久化**

Run: `node --test tests/*.test.js`

Expected: 全部通过。

在一次性应用库或测试库中验证一次 `ChatSession` + `ChatMessage` 写入并查询读回（验证后清理，不要向需要保留数据的运行库写入测试垃圾）。先删除子表 `ChatMessage` 再删除父表 `ChatSession`（外键约束）：

```bash
PYTHONPATH=. DATABASE_URL='postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat' API_KEY=x BASE_URL=x MODEL=x .venv/bin/python - <<'PY'
from sqlmodel import Session, select
from app.core.database import engine, init_db
from app.model.chat import ChatMessage, ChatSession
init_db()
with Session(engine) as db:
    s = ChatSession(); db.add(s); db.commit(); db.refresh(s)
    m = ChatMessage(session_id=s.id, role="user", content="pg check")
    db.add(m); db.commit(); db.refresh(m)
    rows = db.exec(select(ChatMessage).where(ChatMessage.session_id == s.id)).all()
    print(s.id, [(r.role, r.content) for r in rows])
    db.delete(m); db.commit()
    db.delete(s); db.commit()
PY
```

Expected: 输出新会话 id 和 `[('user', 'pg check')]`。

- [ ] **Step 5: 最终状态检查**

```bash
git status --short
```

确认只提交了与本任务相关文件，未把 `.env`、`tests/epub-file/`、`.workbuddy/` 等无关内容加入提交。若前面各步已提交，此任务无需额外提交。
