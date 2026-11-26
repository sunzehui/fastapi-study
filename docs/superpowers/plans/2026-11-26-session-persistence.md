# 会话持久化实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 会话与消息的唯一数据源迁移到 MySQL；浏览器只保存当前会话 id，页面加载时从数据库拉取。

**Architecture:** 新增 `chat_session` 表，`chat_message.session_id` 外键归属；新增 `/api/sessions` CRUD；chat 两个接口带 `session_id` 落库；前端 `sessions.js` 从 localStorage 存储改为 axios API 客户端，`chat.js` 改为异步加载。

**Tech Stack:** FastAPI, SQLModel 0.0.50, SQLAlchemy 2.1, MySQL 5.7 (pymysql), vanilla JS + axios, node:test, unittest.

**Spec:** `docs/superpowers/specs/2026-11-26-session-persistence-design.md`

## Global Constraints

- API 字段用 snake_case（`created_at`、`updated_at`、`session_id`）；前端直接用这些字段名。
- 时间统一 UTC：`datetime.now(UTC)`，禁止 naive datetime（SQLModel 0.0.50 会拒绝）。
- Python 测试必须用 SQLite 内存库（`tests/support.py`），不得写本机 MySQL。
- 验证阶段不得调用真实 LLM（打桩或本地桩），不得留下测试数据。
- 每次提交只 `git add` 本任务涉及的文件，不碰工作区里其他未提交改动（`app/static/*` 旧改动、`app/schema/chat.py` 等）。
- 测试命令：`uv run python -m unittest discover -s tests -p "test_*.py" -v`；JS：`node --test tests/sessions.test.js`。

---

### Task 1: 重建数据模型（ChatSession + session_id）

**Files:**
- Modify: `app/model/chat.py`
- (操作) 删除空的旧表 `chat_message`

**Interfaces:**
- Produces: `ChatSession`（字段 `id: str`, `title: str`, `created_at`, `updated_at`）；`ChatMessage.session_id: str`；模块级 `utcnow() -> datetime`。

- [ ] **Step 1: 删除空的旧表（0 行，已确认无数据）**

```bash
/opt/homebrew/opt/mysql@5.7/bin/mysql -h127.0.0.1 -ufastapi_chat -pfastapi_chat fastapi_chat \
  -e "select count(*) from chat_message; drop table chat_message;"
```

Expected: count 为 0 后 DROP 成功。

- [ ] **Step 2: 改模型**

```python
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Text
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class ChatSession(SQLModel, table=True):
    __tablename__ = "chat_session"

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True, max_length=32)
    title: str = Field(default="新对话")
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class ChatMessage(SQLModel, table=True):
    __tablename__ = "chat_message"

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(foreign_key="chat_session.id", index=True, max_length=32)
    role: str
    content: str = Field(sa_type=Text)
    created_at: datetime = Field(default_factory=utcnow)
```

- [ ] **Step 3: 建表并核对 DDL**

```bash
uv run python -c "from app.core.database import init_db; init_db()"
/opt/homebrew/opt/mysql@5.7/bin/mysql -h127.0.0.1 -ufastapi_chat -pfastapi_chat fastapi_chat \
  -e "show create table chat_session\G show create table chat_message\G"
```

Expected: `chat_message.session_id` 为 `varchar(32) NOT NULL`，带外键与索引。

- [ ] **Step 4: 提交**

```bash
git add app/model/chat.py
git commit -m "Add chat session model and message session link"
```

---

### Task 2: 服务层（标题生成 + 追加消息）+ Python 测试基建

**Files:**
- Create: `app/service/session.py`
- Create: `tests/support.py`
- Create: `tests/test_session_service.py`

**Interfaces:**
- Consumes: Task 1 的 `ChatSession`、`ChatMessage`、`utcnow`。
- Produces:
  - `make_title(text: str) -> str`（压缩空白；空→“新对话”；超过 20 字加 `…`）
  - `append_message(db: Session, chat_session: ChatSession, role: str, content: str) -> None`（会话无消息且 role=user 时生成标题；刷新 `updated_at`；插入消息；commit）
  - `tests/support.py`：`test_engine`、`reset_db()`、`make_session() -> str`、`stored_messages() -> list[tuple[str, str, str]]`

- [ ] **Step 1: 写失败测试 `tests/test_session_service.py`**

```python
import unittest

from sqlmodel import Session, select

from app.model.chat import ChatMessage, ChatSession
from app.service.session import append_message, make_title
from support import make_session, reset_db, test_engine


class MakeTitleTest(unittest.TestCase):
    def test_flattens_whitespace(self):
        self.assertEqual(make_title("  你好   世界  "), "你好 世界")

    def test_blank_falls_back_to_default(self):
        self.assertEqual(make_title("   "), "新对话")

    def test_truncates_after_20_chars(self):
        self.assertEqual(make_title("一" * 20), "一" * 20)
        self.assertEqual(make_title("一" * 21), f"{'一' * 20}…")


class AppendMessageTest(unittest.TestCase):
    def setUp(self):
        reset_db()

    def test_first_user_message_sets_title_then_assistant_keeps_it(self):
        session_id = make_session()
        with Session(test_engine) as db:
            chat_session = db.get(ChatSession, session_id)
            append_message(db, chat_session, "user", "第一句话")
            append_message(db, chat_session, "assistant", "回答内容")
        with Session(test_engine) as db:
            stored = db.get(ChatSession, session_id)
            self.assertEqual(stored.title, "第一句话")
            count = len(db.exec(select(ChatMessage)).all())
            self.assertEqual(count, 2)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 写测试基建 `tests/support.py`**

```python
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

import app.core.database as database
from app.model.chat import ChatMessage, ChatSession

test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
database.engine = test_engine
database.init_db()


def reset_db() -> None:
    with Session(test_engine) as session:
        for row in session.exec(select(ChatMessage)).all():
            session.delete(row)
        for row in session.exec(select(ChatSession)).all():
            session.delete(row)
        session.commit()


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

- [ ] **Step 3: 跑测试确认失败**

Run: `uv run python -m unittest tests.test_session_service -v`
Expected: FAIL（`ModuleNotFoundError: No module named 'app.service.session'`）

（若该模块路径方式导入失败，改用 `cd tests` 不可取；直接 `uv run python -m unittest discover -s tests -p "test_session_service.py" -v`。）

- [ ] **Step 4: 实现 `app/service/session.py`**

```python
from datetime import UTC, datetime

from sqlmodel import Session, select

from ..model.chat import ChatMessage, ChatSession

TITLE_MAX = 20
DEFAULT_TITLE = "新对话"


def make_title(text: str) -> str:
    flat = " ".join(str(text or "").split())
    if not flat:
        return DEFAULT_TITLE
    if len(flat) > TITLE_MAX:
        return flat[:TITLE_MAX] + "…"
    return flat


def append_message(
    db: Session,
    chat_session: ChatSession,
    role: str,
    content: str,
) -> None:
    has_messages = (
        db.exec(
            select(ChatMessage.id)
            .where(ChatMessage.session_id == chat_session.id)
            .limit(1)
        ).first()
        is not None
    )
    if role == "user" and not has_messages:
        chat_session.title = make_title(content)
    chat_session.updated_at = datetime.now(UTC)
    db.add(ChatMessage(session_id=chat_session.id, role=role, content=content))
    db.add(chat_session)
    db.commit()
```

- [ ] **Step 5: 跑测试确认通过**

Run: `uv run python -m unittest discover -s tests -p "test_session_service.py" -v`
Expected: 4 tests PASS

- [ ] **Step 6: 提交**

```bash
git add app/service/session.py tests/support.py tests/test_session_service.py
git commit -m "Add session title and message append service"
```

---

### Task 3: 会话 API

**Files:**
- Create: `app/schema/session.py`
- Create: `app/api/session.py`
- Modify: `app/main.py`（注册路由）
- Create: `tests/test_sessions_api.py`

**Interfaces:**
- Consumes: `get_session` 依赖、`ChatSession`/`ChatMessage`、`append_message`。
- Produces:
  - `GET /api/sessions` → `list[{id, title, created_at, updated_at}]`（`updated_at` 倒序）
  - `POST /api/sessions` → 201 同上单条
  - `GET /api/sessions/{session_id}` → 上述字段 + `messages: [{role, content, created_at}]`（id 升序）
  - `DELETE /api/sessions/{session_id}` → 204
  - 不存在一律 404，`detail="会话不存在"`

- [ ] **Step 1: 写失败测试 `tests/test_sessions_api.py`**

```python
import unittest

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.main import app
from app.model.chat import ChatMessage
from support import make_session, reset_db, stored_messages, test_engine
from app.service.session import append_message
from app.model.chat import ChatSession

client = TestClient(app)


class SessionsApiTest(unittest.TestCase):
    def setUp(self):
        reset_db()

    def test_create_returns_default_title(self):
        resp = client.post("/api/sessions")
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(set(data), {"id", "title", "created_at", "updated_at"})
        self.assertEqual(data["title"], "新对话")

    def test_list_orders_by_updated_at_desc(self):
        first = make_session()
        second = make_session()
        with Session(test_engine) as db:
            append_message(db, db.get(ChatSession, first), "user", "更新第一个")
        ids = [item["id"] for item in client.get("/api/sessions").json()]
        self.assertEqual(ids, [first, second])

    def test_detail_returns_messages_in_order(self):
        session_id = make_session()
        with Session(test_engine) as db:
            chat_session = db.get(ChatSession, session_id)
            append_message(db, chat_session, "user", "你好")
            append_message(db, chat_session, "assistant", "你好呀")
        data = client.get(f"/api/sessions/{session_id}").json()
        self.assertEqual(data["title"], "你好")
        self.assertEqual(
            [(m["role"], m["content"]) for m in data["messages"]],
            [("user", "你好"), ("assistant", "你好呀")],
        )

    def test_unknown_session_returns_404(self):
        self.assertEqual(client.get("/api/sessions/nope").status_code, 404)
        self.assertEqual(client.delete("/api/sessions/nope").status_code, 404)

    def test_delete_removes_session_and_messages(self):
        session_id = make_session()
        with Session(test_engine) as db:
            append_message(db, db.get(ChatSession, session_id), "user", "要删掉")
        self.assertEqual(client.delete(f"/api/sessions/{session_id}").status_code, 204)
        self.assertEqual(client.get(f"/api/sessions/{session_id}").status_code, 404)
        self.assertEqual(stored_messages(), [])


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run python -m unittest discover -s tests -p "test_sessions_api.py" -v`
Expected: FAIL（404 或路由不存在）

- [ ] **Step 3: 实现 `app/schema/session.py`**

```python
from datetime import datetime

from pydantic import BaseModel


class SessionPublic(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class MessagePublic(BaseModel):
    role: str
    content: str
    created_at: datetime


class SessionDetail(SessionPublic):
    messages: list[MessagePublic]
```

- [ ] **Step 4: 实现 `app/api/session.py`**

```python
from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from ..core.database import get_session
from ..model.chat import ChatMessage, ChatSession
from ..schema.session import SessionDetail, SessionPublic

router = APIRouter(
    prefix="/api/sessions",
    tags=["sessions"],
    responses={404: {"description": "会话不存在"}},
)


def to_public(chat_session: ChatSession) -> dict:
    return {
        "id": chat_session.id,
        "title": chat_session.title,
        "created_at": chat_session.created_at,
        "updated_at": chat_session.updated_at,
    }


@router.get("", response_model=list[SessionPublic])
def list_sessions(db: Session = Depends(get_session)):
    sessions = db.exec(select(ChatSession).order_by(ChatSession.updated_at.desc())).all()
    return [to_public(item) for item in sessions]


@router.post("", response_model=SessionPublic, status_code=201)
def create_session(db: Session = Depends(get_session)):
    chat_session = ChatSession()
    db.add(chat_session)
    db.commit()
    db.refresh(chat_session)
    return to_public(chat_session)


@router.get("/{session_id}", response_model=SessionDetail)
def get_session_detail(session_id: str, db: Session = Depends(get_session)):
    chat_session = db.get(ChatSession, session_id)
    if chat_session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    messages = db.exec(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id)
    ).all()
    return {
        **to_public(chat_session),
        "messages": [
            {"role": m.role, "content": m.content, "created_at": m.created_at}
            for m in messages
        ],
    }


@router.delete("/{session_id}", status_code=204)
def delete_session(session_id: str, db: Session = Depends(get_session)):
    chat_session = db.get(ChatSession, session_id)
    if chat_session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    for message in db.exec(
        select(ChatMessage).where(ChatMessage.session_id == session_id)
    ).all():
        db.delete(message)
    db.delete(chat_session)
    db.commit()
```

- [ ] **Step 5: 在 `app/main.py` 注册路由**

```python
from app.api import api, chat, session
...
app.include_router(session.router)
```

- [ ] **Step 6: 跑测试确认通过**

Run: `uv run python -m unittest discover -s tests -p "test_sessions_api.py" -v`
Expected: 5 tests PASS

- [ ] **Step 7: 提交**

```bash
git add app/schema/session.py app/api/session.py app/main.py tests/test_sessions_api.py
git commit -m "Add session CRUD API"
```

---

### Task 4: chat 接口接 session_id

**Files:**
- Modify: `app/api/chat.py`
- Modify: `tests/test_chat.py`

**Interfaces:**
- Consumes: Task 2 的 `append_message`、Task 3 的会话存在性。
- Produces: `ChatRequest.session_id: str` 必填；未知会话 404、不调 LLM。

- [ ] **Step 1: 更新测试 `tests/test_chat.py`**

顶部改为使用共享测试库（删除文件里原有的 `test_engine`/`stored_messages`/`clear_messages` 定义）：

```python
import app.core.database as database
from app.service import llm
from support import make_session, reset_db, stored_messages, test_engine

client = TestClient(app)
```

两个测试类的 `setUp` 都改为：

```python
    def setUp(self):
        reset_db()
        self.session_id = make_session()
```

所有 `client.post("/api/chat"...` / `client.post("/api/chat/stream"...` 的 json 加 `"session_id": self.session_id`。

断言改为带 session_id 的三元组：

```python
        self.assertEqual(
            stored_messages(),
            [
                (self.session_id, "user", "hi"),
                (self.session_id, "assistant", "你好"),
            ],
        )
```

上游失败用例：

```python
        self.assertEqual(stored_messages(), [(self.session_id, "user", "hi")])
```

空消息用例：

```python
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(stored_messages(), [])
```

新增用例：

```python
    def test_unknown_session_returns_404_without_calling_llm(self):
        completions = FakeSyncCompletions(
            ChatCompletionMessage(role="assistant", content="不该被调用", refusal=None)
        )
        with mock.patch.object(llm, "_client", FakeSyncClient(completions)):
            resp = client.post("/api/chat", json={"q": "hi", "session_id": "missing"})
        self.assertEqual(resp.status_code, 404)
        self.assertIsNone(completions.kwargs)
        self.assertEqual(stored_messages(), [])
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run python -m unittest discover -s tests -p "test_chat.py" -v`
Expected: FAIL（缺 session_id 时 422 / 404 用例失败）

- [ ] **Step 3: 改 `app/api/chat.py`**

```python
from ..model.chat import ChatSession
from ..service.session import append_message


class ChatRequest(BaseModel):
    q: str
    messages: list[ChatCompletionMessageParam] = []
    session_id: str


@router.post("")
def chat(body: ChatRequest, db: Session = Depends(get_session)):
    # 参数验证（原逻辑不变）
    ...
    chat_session = db.get(ChatSession, body.session_id)
    if chat_session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    messages = [*body.messages, {"role": "user", "content": body.q}]
    append_message(db, chat_session, "user", body.q)
    message = chat_completion(messages)
    append_message(db, chat_session, "assistant", message.content or "")
    return message


@router.post("/stream")
async def stream(body: ChatRequest):
    historyMsg = [*body.messages, {"role": "user", "content": body.q}]
    with session_scope() as db:
        chat_session = db.get(ChatSession, body.session_id)
        if chat_session is None:
            raise HTTPException(status_code=404, detail="会话不存在")
        append_message(db, chat_session, "user", body.q)

    def save_reply(text: str) -> None:
        with session_scope() as db:
            chat_session = db.get(ChatSession, body.session_id)
            if chat_session is None:
                return
            append_message(db, chat_session, "assistant", text)

    return StreamingResponse(event_generator(historyMsg, on_finish=save_reply), ...)
```

- [ ] **Step 4: 跑全部 Python 测试**

Run: `uv run python -m unittest discover -s tests -p "test_*.py" -v`
Expected: 全部 PASS

- [ ] **Step 5: 提交**

```bash
git add app/api/chat.py tests/test_chat.py
git commit -m "Persist chat messages under session id"
```

---

### Task 5: 前端 sessions.js 改 API 客户端

**Files:**
- Modify: `app/static/sessions.js`
- Modify: `tests/sessions.test.js`

**Interfaces:**
- Produces: `ChatSessions.createClient(http, storage?)`，方法 `list/create/get/remove`（返回 Promise）与 `getActiveId/setActiveId`（localStorage，key `fastapi-chat.active.v1`）。

- [ ] **Step 1: 重写 `app/static/sessions.js`**

```javascript
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(root);
  } else {
    root.ChatSessions = factory(root);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  const STORAGE_KEYS = {
    active: "fastapi-chat.active.v1",
  };

  function defaultStorage() {
    try {
      return root.localStorage ?? null;
    } catch {
      return null;
    }
  }

  function createClient(http, storage = defaultStorage()) {
    async function list() {
      const { data } = await http.get("/api/sessions");
      return data;
    }

    async function create() {
      const { data } = await http.post("/api/sessions");
      return data;
    }

    async function get(id) {
      const { data } = await http.get(`/api/sessions/${encodeURIComponent(id)}`);
      return data;
    }

    async function remove(id) {
      await http.delete(`/api/sessions/${encodeURIComponent(id)}`);
    }

    function getActiveId() {
      if (!storage) return null;
      try {
        return storage.getItem(STORAGE_KEYS.active) || null;
      } catch {
        return null;
      }
    }

    function setActiveId(id) {
      if (!storage) return;
      try {
        if (id) storage.setItem(STORAGE_KEYS.active, id);
        else storage.removeItem(STORAGE_KEYS.active);
      } catch {
        // 存储不可用时忽略，不阻断对话
      }
    }

    return { list, create, get, remove, getActiveId, setActiveId };
  }

  return { createClient, STORAGE_KEYS };
});
```

- [ ] **Step 2: 重写 `tests/sessions.test.js`**

```javascript
const test = require("node:test");
const assert = require("node:assert");
const { createClient, STORAGE_KEYS } = require("../app/static/sessions.js");

function fakeStorage(seed = {}) {
  const data = new Map(Object.entries(seed));
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
  };
}

function fakeHttp(handlers = {}) {
  const calls = [];
  async function call(method, url) {
    calls.push({ method, url });
    const handler = handlers[`${method} ${url}`];
    if (!handler) throw new Error(`unexpected ${method} ${url}`);
    return { data: handler() };
  }
  return {
    calls,
    get: (url) => call("GET", url),
    post: (url) => call("POST", url),
    delete: (url) => call("DELETE", url),
  };
}

test("list 请求会话列表接口", async () => {
  const sessions = [{ id: "s1", title: "你好" }];
  const http = fakeHttp({ "GET /api/sessions": () => sessions });
  const client = createClient(http, fakeStorage());

  assert.deepStrictEqual(await client.list(), sessions);
  assert.deepStrictEqual(http.calls, [{ method: "GET", url: "/api/sessions" }]);
});

test("create 请求创建接口", async () => {
  const created = { id: "s1", title: "新对话" };
  const http = fakeHttp({ "POST /api/sessions": () => created });
  const client = createClient(http, fakeStorage());

  assert.deepStrictEqual(await client.create(), created);
  assert.deepStrictEqual(http.calls, [{ method: "POST", url: "/api/sessions" }]);
});

test("get 对 id 做 URL 编码", async () => {
  const detail = { id: "a/b", messages: [] };
  const http = fakeHttp({ "GET /api/sessions/a%2Fb": () => detail });
  const client = createClient(http, fakeStorage());

  assert.deepStrictEqual(await client.get("a/b"), detail);
});

test("remove 请求删除接口", async () => {
  const http = fakeHttp({ "DELETE /api/sessions/s1": () => null });
  const client = createClient(http, fakeStorage());

  await client.remove("s1");
  assert.deepStrictEqual(http.calls, [{ method: "DELETE", url: "/api/sessions/s1" }]);
});

test("active 会话 id 可保存、恢复和清除", () => {
  const storage = fakeStorage();
  const client = createClient(fakeHttp(), storage);

  client.setActiveId("s1");
  assert.strictEqual(createClient(fakeHttp(), storage).getActiveId(), "s1");
  assert.strictEqual(storage.getItem(STORAGE_KEYS.active), "s1");

  client.setActiveId(null);
  assert.strictEqual(client.getActiveId(), null);
});

test("storage 抛错时不抛出", () => {
  const broken = {
    getItem() {
      throw new Error("denied");
    },
    setItem() {
      throw new Error("denied");
    },
    removeItem() {
      throw new Error("denied");
    },
  };
  const client = createClient(fakeHttp(), broken);

  assert.strictEqual(client.getActiveId(), null);
  assert.doesNotThrow(() => client.setActiveId("s1"));
});
```

- [ ] **Step 3: 跑 Node 测试**

Run: `node --test tests/sessions.test.js`
Expected: 6 tests PASS

- [ ] **Step 4: 提交**

```bash
git add app/static/sessions.js tests/sessions.test.js
git commit -m "Switch session store to API client"
```

---

### Task 6: chat.js 接新 store

**Files:**
- Modify: `app/static/chat.js`

**Interfaces:**
- Consumes: `window.ChatSessions.createClient(window.axios)`；接口返回 snake_case。
- Produces: 页面加载异步拉取列表与当前会话；发送时自动建会话并带 `session_id`。

- [ ] **Step 1: 初始化与缓存**

```javascript
const store = window.ChatSessions.createClient(window.axios);

let sessionsCache = [];

async function refreshSessions() {
  try {
    sessionsCache = await store.list();
  } catch {
    sessionsCache = [];
  }
  renderSessionList(sessionsCache);
  const active = sessionsCache.find((item) => item.id === activeSessionId);
  if (active) chatTitle.textContent = active.title;
  return sessionsCache;
}
```

- [ ] **Step 2: `recordMessage` 只留内存历史**

```javascript
function recordMessage(role, content) {
  historyMessage.push({ role, content });
}
```

- [ ] **Step 3: `renderSessionList(sessions)` 改为接收列表并用 `updated_at`**

```javascript
function renderSessionList(sessions) {
  sessionListEl.replaceChildren();
  sessionEmpty.hidden = sessions.length > 0;

  for (const session of sessions) {
    const item = document.createElement("li");
    item.className = "session-item";
    if (session.id === activeSessionId) item.classList.add("active");

    const open = document.createElement("button");
    open.type = "button";
    open.className = "session-open";
    if (session.id === activeSessionId) open.setAttribute("aria-current", "true");
    const title = document.createElement("span");
    title.className = "session-title";
    title.textContent = session.title;
    const time = document.createElement("span");
    time.className = "session-time";
    time.textContent = formatTime(session.updated_at);
    open.append(title, time);
    open.addEventListener("click", () => openSession(session.id));

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "session-delete";
    remove.title = "删除会话";
    remove.setAttribute("aria-label", `删除会话：${session.title}`);
    remove.innerHTML = DELETE_ICON;
    remove.addEventListener("click", () => removeSession(session.id));

    item.append(open, remove);
    sessionListEl.append(item);
  }
}
```

- [ ] **Step 4: `openSession` / `removeSession` / `startDraft` 改异步/接口**

```javascript
async function openSession(id) {
  if (streaming || id === activeSessionId) {
    closeSidebar();
    return;
  }
  try {
    const session = await store.get(id);
    activeSessionId = session.id;
    store.setActiveId(session.id);
    renderMessages(session.messages);
    chatTitle.textContent = session.title;
    scrollToBottom(true);
    closeSidebar();
    input.focus();
  } catch {
    await refreshSessions();
  }
}

async function removeSession(id) {
  if (streaming) return;
  try {
    await store.remove(id);
  } catch {
    return;
  }
  if (id !== activeSessionId) {
    await refreshSessions();
    return;
  }
  activeSessionId = null;
  store.setActiveId(null);
  const sessions = await refreshSessions();
  const next = sessions[0];
  if (!next) {
    startDraft();
    return;
  }
  await openSession(next.id);
}
```

`startDraft` 中把 `renderSessionList()` 改为 `renderSessionList(sessionsCache)`，其余不变。

- [ ] **Step 5: `send()` 建会话并带 `session_id`**

在 `if (!activeSessionId) { store.create() ... }` 处替换为：

```javascript
  if (!activeSessionId) {
    try {
      const session = await store.create();
      activeSessionId = session.id;
      store.setActiveId(session.id);
    } catch {
      setStreaming(false);
      input.value = text;
      autoGrow();
      updateSendState();
      return;
    }
  }
```

请求体两处改为：

```javascript
{ q: text, messages, session_id: activeSessionId }
```

```javascript
{ q: text, messages: requestMessages, session_id: activeSessionId }
```

`finally` 块内追加：

```javascript
    if (token === generation) {
      await refreshSessions();
      setStreaming(false);
      scrollToBottom();
      input.focus();
    }
```

- [ ] **Step 6: `boot()` 改异步**

```javascript
async function boot() {
  const sessions = await refreshSessions();
  const lastId = store.getActiveId();
  const target = sessions.find((item) => item.id === lastId) ?? sessions[0];
  if (!target) {
    startDraft();
    return;
  }
  try {
    const session = await store.get(target.id);
    activeSessionId = session.id;
    store.setActiveId(session.id);
    renderMessages(session.messages);
    chatTitle.textContent = session.title;
    scrollToBottom(true);
  } catch {
    startDraft();
  }
}
```

- [ ] **Step 7: 语法检查与提交**

Run: `node --check app/static/chat.js`
Expected: 无输出（通过）

```bash
git add app/static/chat.js
git commit -m "Load sessions from API in chat UI"
```

---

### Task 7: 真实 MySQL + 浏览器端到端验收

**Files:** 无代码改动（仅验证；临时桩放 `/tmp`，不提交）

**Interfaces:** 无

- [ ] **Step 1: 启动本地 LLM 桩与临时服务（不用真 LLM、换端口）**

在 `/tmp/llm_stub.py` 起一个最小 OpenAI 兼容 SSE 服务（`/v1/chat/completions`，`stream=true` 时返回两段 `data: {"choices":[{"delta":{"content":"桩回复"}}]}`，最后 `data: [DONE]`）。然后：

```bash
DATABASE_URL="mysql+pymysql://fastapi_chat:fastapi_chat@127.0.0.1:3306/fastapi_chat?charset=utf8mb4" \
BASE_URL=http://127.0.0.1:8012/v1 API_KEY=stub MODEL=stub \
uv run uvicorn app.main:app --port 8011
```

- [ ] **Step 2: 浏览器走一遍**

打开 `http://127.0.0.1:8011/`：发一条消息 → 侧栏出现会话且标题来自首条消息 → 刷新页面 → 会话与消息从数据库恢复 → 新建第二个会话并切换 → 删除一个会话。

- [ ] **Step 3: 核对数据库并清理**

```bash
/opt/homebrew/opt/mysql@5.7/bin/mysql -h127.0.0.1 -ufastapi_chat -pfastapi_chat fastapi_chat \
  -e "select count(*) from chat_session; select session_id, role, content from chat_message;"
```

记录行数作为证据，然后删除本次验收产生的行（按验收前记录的最大 id 删除），并停掉两个临时进程（8011/8012）。

- [ ] **Step 4: 复跑全部测试**

```bash
uv run python -m unittest discover -s tests -p "test_*.py" -v
node --test tests/sessions.test.js tests/sse.test.js
```

Expected: 全绿。

---

## 自检

- Spec 覆盖：数据模型（Task 1）、标题与 updated_at（Task 2）、四个会话接口（Task 3）、chat 带 session_id（Task 4）、前端 API 客户端（Task 5）、页面加载拉取/当前 id（Task 6）、验收（Task 7）。
- 类型一致：`session_id`、`updated_at`、`created_at` 命名前后一致；`append_message(db, chat_session, role, content)` 三处调用一致。
- 无占位符；每个代码步骤都有完整代码。