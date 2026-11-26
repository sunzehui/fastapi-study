# 会话持久化设计（数据库为准）

日期：2026-11-26
状态：已确认（用户批准）

## 背景

当前会话列表与消息全部存在浏览器 localStorage（`app/static/sessions.js`），刷新页面只能靠本机缓存恢复，换浏览器/设备即丢失。后端已接入 SQLModel + MySQL，`ChatMessage` 只按条落库、没有会话归属。

本设计把会话与消息的**唯一数据源**迁到 MySQL：前端只保存“当前会话 id”，页面加载时从数据库拉取会话列表与消息。

## 已确认的决策

1. **LLM 历史仍由前端提供**：请求体继续携带 `messages`，后端只负责存储，不按 `session_id` 组装上下文。
2. **会话在首条消息时创建**：点“新对话”只清空草稿；首次发送时先 `POST /api/sessions`，再发消息，避免列表里出现空会话。
3. **当前会话 id 存 localStorage**：`sessions.js` 的 active id 能力保留，仅会话与消息数据移到数据库。
4. **开发期重建空表**：当前 `chat_message` 表 0 行且缺 `session_id` 列；`create_all` 不会修改已有表，直接 `DROP TABLE chat_message` 后由启动时 `create_all` 重建。

## 数据模型

新表 `chat_session`：

| 列 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `VARCHAR(36)` 主键 | UUID4 十六进制字符串，服务端生成 |
| `title` | `VARCHAR(255)` | 默认“新对话”；首条用户消息取前 20 字，超出加 `…` |
| `created_at` | `DATETIME` | UTC，服务端默认值 |
| `updated_at` | `DATETIME` | UTC；每次追加消息刷新 |

`ChatMessage` 增加：

- `session_id: str`，外键 `chat_session.id`，建索引，非空
- `role`、`content`（`TEXT`）、`created_at` 不变

标题与 `updated_at` 由服务端维护（从 `sessions.js` 迁移到 Python），前端不再计算标题。

## 接口

新路由文件 `app/api/session.py`，前缀 `/api/sessions`：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/sessions` | 返回 `[{id, title, created_at, updated_at}]`，按 `updated_at` 倒序 |
| POST | `/api/sessions` | 201，创建空会话，返回会话对象 |
| GET | `/api/sessions/{id}` | 返回会话对象 + `messages: [{role, content, created_at}]`（按 id 升序）；不存在 404 |
| DELETE | `/api/sessions/{id}` | 204，先删该会话消息再删会话；不存在 404 |

`POST /api/chat` 与 `POST /api/chat/stream`：

- 请求体新增 `session_id: str`（必填）
- 会话不存在返回 404，且不调用上游 LLM
- user/assistant 消息按 `session_id` 落库；assistant 消息写入时刷新会话 `updated_at`；若该会话此前没有任何消息，用这条用户消息生成标题
- 流式接口保持现有行为：上游成功结束才写 assistant；上游报错只保留 user 消息

## 前端

`sessions.js`：

- 改为 API 客户端 `createClient(http)`，方法：`list()`、`create()`、`get(id)`、`remove(id)`
- 保留 `getActiveId()` / `setActiveId(id)`（localStorage，key `fastapi-chat.active.v1` 不变）
- 删除 `makeTitle`、消息本地存储逻辑；对应测试迁移到 Python

`chat.js`：

- `boot()` 改异步：拉 `GET /api/sessions` → 读 active id；若无效则取列表第一条 → `GET /api/sessions/{id}` 渲染消息；列表为空则进草稿态
- `send()`：无 active id 时先 `POST /api/sessions`；请求体带 `session_id`；完成后刷新侧栏列表（标题与时间由服务端返回）
- `openSession()` / `removeSession()` 走接口；删除当前会话后自动切到列表第一条
- 消息不再写 localStorage；页面加载接口失败时退为草稿态，输入不阻塞

## 测试与验收

- 新增 `tests/test_sessions_api.py`：创建/列表/详情/删除、404、标题生成与 20 字截断、按 `updated_at` 排序、删除级联、chat 带 `session_id` 落库、未知 `session_id` 404
- 更新 `tests/test_chat.py`：请求体补 `session_id`，断言消息挂在该会话下
- 重写 `tests/sessions.test.js`：用假 http 测 API 客户端（含 active id 存取）；旧 localStorage 存储测试删除
- 验收：Python 与 Node 测试全绿；真实 MySQL 上用浏览器走一遍“新建 → 刷新恢复 → 切换会话 → 删除”，并给出库中行数证据

## 不做（YAGNI）

- 多用户与鉴权
- 消息分页/懒加载
- Alembic 迁移（开发期直接重建空表）

## 实施顺序

1. DROP 空表 `chat_message`
2. 模型：`ChatSession` + `ChatMessage.session_id`；服务端标题工具
3. 接口：`app/api/session.py` 四个接口；chat 两个接口接 `session_id`
4. Python 测试（先写失败用例再实现）
5. 前端：`sessions.js` API 客户端、`chat.js` 接线；重写 Node 测试
6. 真实 MySQL 浏览器验收与数据清理