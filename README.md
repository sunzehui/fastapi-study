# FastAPI Study — LLM 对话与知识库问答服务

用 FastAPI 封装的 LLM 对话应用：支持多轮会话持久化、Agent 切换、工具调用与写操作确认、调用日志后台，以及多知识库 RAG（上传解析 → 切分 → 向量化 → 入库 → 检索）和聊天时调用所选知识库检索并润色回答。

## 功能

- **对话**：普通（`POST /api/chat`）与流式（`POST /api/chat/stream`，SSE）两种模式；参数校验、上下文长度限制与异常处理。助手回复按 Markdown 渲染，支持 GFM 与 LaTeX 公式（`$...$` 行内、`$$...$$` 或 `\[...\]` 块级，本地 KaTeX 离线渲染）。
- **会话管理**：会话/消息落库（PostgreSQL），绑定 Agent，支持列表、新建、详情、删除。
- **助手入口**：根路径 `/assistants`（标题「智囊团」）为助手选择页，卡片展示助手 logo（代码中配置：内置助手在各自 Agent 类的 `logo` 属性，`KNOWLEDGE_AGENT_LOGO` 用于知识助手）与描述；选中后进入 `/chat/{agent}` 与该助手对话，聊天页顶部显示当前助手 logo 与名称徽标，「切换助手」返回选择页，侧边栏只展示该助手的历史会话。卡片上的「绑定知识库」可为内置助手（如食谱助手、通用助手）绑定 1–5 个知识库（可为空表示不检索），保存后该助手对话时自动检索绑定的知识库并注入资料。
- **Agent**：
  - `pantry` 食谱助手（默认）：记录食材（名称、数量、单位、分类、过期时间）、查询库存与临期提醒；写操作先生成待确认记录，由用户确认或取消。
  - `general` 通用助手：不调用工具，直接回答一般问题。
- **知识库**：
  - 多知识库管理（列表、新建、删除），知识库名即 Qdrant 集合名，数据互相隔离。
  - 入库流程：上传解析（PDF / Word / TXT / Markdown / EPUB，由 Docling 转换为 Markdown 文本）→ 切分（定长 / 按行 / 按段）→ 向量化 → 写入。
  - 条目浏览（游标分页）、单条删除、整库清空、库内检索预览。
  - 知识库页面 `/knowledge`（列表）、`/knowledge/new`（新建）、`/knowledge/base/{name}`（入库与条目管理）。
- **聊天接入知识库**：聊天页不再手动勾选知识库；检索范围由当前助手在后台配置的知识库决定（知识助手页面/接口配置），普通助手默认不检索。发送时后端校验知识库存在后逐库做混合检索（向量 + BM25，RRF 融合）、按融合分合并排序，把命中片段与「依据资料润色回答、标注来源、不编造」的要求注入系统提示。回答上方展示可展开的知识卡片（来源、所属库、相关度、片段），用户消息下方标注所用知识库。流式与非流式均支持。
- **知识助手后台**：`/admin/assistants` 新建、编辑、删除知识助手；每个助手可绑定 1–5 个知识库并设置独立提示词。在 `/chat/{知识助手id}` 对话页中检索范围由服务端锁定为所绑定的知识库（忽略请求里传入的 `knowledge_bases`，知识库缺失时直接报错），并叠加「仅依据本轮检索资料作答」的约束；修改助手配置后，已有会话从下一次提问起生效。管理接口：`GET/POST /api/admin/assistants`、`PUT/DELETE /api/admin/assistants/{id}`。
- **调用日志后台**：`/admin` 查看每次 LLM 调用（含工具调用的多轮）的请求消息、响应、工具调用、token 用量、耗时与错误，支持按会话、模型、状态、时间筛选。

## 快速开始

环境：Python 3.14+、[uv](https://docs.astral.sh/uv/)、PostgreSQL；前端测试需要 Node.js。

提前启动 PostgreSQL，并准备空的应用程序库与测试库：

```sql
CREATE DATABASE fastapi_chat;
CREATE DATABASE fastapi_chat_test;
```

应用库与测试库均需为空库；旧 MySQL/SQLite 数据不迁移。

```bash
uv sync

# 在项目根目录准备 .env（见下方「配置」）
uv run uvicorn app.main:app --reload
```

启动后访问：

| 地址 | 说明 |
| --- | --- |
| http://127.0.0.1:8000/ | 助手选择页（同 `/assistants`） |
| http://127.0.0.1:8000/chat/{agent} | 指定助手的聊天页，顶部显示当前助手，只列该助手的历史会话 |
| http://127.0.0.1:8000/knowledge | 知识库列表 |
| http://127.0.0.1:8000/knowledge/new | 新建知识库 |
| http://127.0.0.1:8000/knowledge/base/{name} | 知识库入库与条目管理 |
| http://127.0.0.1:8000/admin | LLM 调用日志 |
| http://127.0.0.1:8000/docs | OpenAPI 文档 |

## 配置

在项目根目录创建 `.env`：

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `BASE_URL` | 是 | OpenAI 兼容接口地址 |
| `API_KEY` | 是 | 接口密钥 |
| `MODEL` | 是 | 模型名 |
| `DATABASE_URL` | 是 | 数据库连接串，例如 `postgresql+psycopg://user:password@127.0.0.1:5432/fastapi_chat` |

后端测试还需在 shell 中导出 `TEST_DATABASE_URL`（不要写入 `.env`，应用配置不允许未知字段），例如 `postgresql+psycopg://user:password@127.0.0.1:5432/fastapi_chat_test`；应用运行不需要该变量。

RAG 相关配置有默认值，可选覆盖：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `RAG_QDRANT_PATH` | `.qdrant` | 嵌入式 Qdrant 本地数据目录 |
| `RAG_COLLECTION` | `knowledge` | 缺省集合名（脚本兼容用，页面按知识库名访问） |
| `RAG_EMBED_MODEL` | `BAAI/bge-small-zh-v1.5` | fastembed 本地向量模型，首次调用会下载模型文件 |
| `RAG_CHUNK_SIZE` | `800` | 默认切分块长度（字符） |
| `RAG_CHUNK_OVERLAP` | `400` | 默认切分重叠长度（默认 Size 800 的 50%） |
| `RAG_TOP_K` | `5` | 默认检索返回条数 |

## 主要接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/health` | 健康检查 |
| `POST` | `/api/chat` | 对话；请求 `{q, messages, session_id, knowledge_bases?}`，返回 `{role, content, pending, knowledge?}` |
| `POST` | `/api/chat/stream` | 流式对话；SSE 推送 `content` 增量、`tools`、`pending`、`knowledge`（首帧，若选了知识库）、`error`，以 `[DONE]` 结束 |
| `GET` / `POST` | `/api/sessions` | 会话列表（可按 `agent` 筛选） / 新建会话（可指定 `agent`） |
| `GET` / `DELETE` | `/api/sessions/{id}` | 会话详情 / 删除会话 |
| `GET` | `/api/agents` | Agent 列表（含内置助手绑定知识库与 `builtin` 标记） |
| `PUT` | `/api/agents/{name}/knowledge` | 为内置助手绑定知识库 `{bases}`（最多 5 个，传空数组清空绑定） |
| `POST` | `/api/pantry/pending/{id}/confirm` | 确认待执行的写操作 |
| `POST` | `/api/pantry/pending/{id}/cancel` | 取消待执行的写操作 |
| `GET` | `/api/admin/llm-logs` | LLM 调用日志列表（筛选：`session_id`、`model`、`status`、`start`、`end`、分页） |
| `GET` | `/api/admin/llm-logs/{id}` | 调用日志详情 |
| `POST` | `/api/knowledge/upload` | 上传并解析文件（返回纯文本） |
| `POST` | `/api/knowledge/split` | 切分文本 |
| `POST` | `/api/knowledge/embed` | 批量向量化，生成待写入的点 |
| `POST` | `/api/knowledge/embed/stream` | 流式向量化（NDJSON）：按批推送 `progress`（`done`/`total`），以 `done` 或 `error` 结束 |
| `GET` / `POST` | `/api/knowledge/bases` | 知识库列表（含块数）/ 新建知识库 |
| `POST` | `/api/knowledge/bases/{name}/rename` | 知识库改名 `{name}`（迁移全部点到新集合）；重名 409 |
| `DELETE` | `/api/knowledge/bases/{name}` | 删除知识库（不可恢复） |
| `POST` | `/api/knowledge/bases/{name}/ingest` | 把向量化结果写入指定知识库 |
| `POST` | `/api/knowledge/bases/{name}/search` | 在指定知识库内检索 |
| `GET` | `/api/knowledge/bases/{name}/items` | 条目分页列表 |
| `DELETE` | `/api/knowledge/bases/{name}/items` | 清空指定知识库（保留库） |
| `DELETE` | `/api/knowledge/bases/{name}/items/{id}` | 删除单条知识块 |

## 项目结构

```text
app/
  main.py            # FastAPI 入口、页面路由与静态资源挂载
  api/               # 路由：chat / session / knowledge / admin / health
  agents/            # Agent 抽象、注册表、通用助手、食谱助手（pantry 含模型/工具/接口）
  core/              # 配置（.env）与数据库
  model/             # SQLModel 表：会话、消息、LLM 调用日志等
  schema/            # Pydantic 请求/响应模型
  service/           # LLM 调用与流式事件、会话落库、工具归一化、聊天知识库检索编排、日志记录
  rag/               # 解析、切分、本地 embedding、Qdrant 读写、检索流程
  templates/         # Jinja2 页面：聊天、知识库列表/新建/详情、日志后台
  static/            # 前端 JS/CSS（chat、knowledge、knowledge-picker、sessions、markdown、sse 等）
tests/               # pytest 后端测试 + node:test 前端测试
docs/                # RAG 环境说明与各功能设计/计划文档
scripts/             # rag_env_check.py 环境自检脚本
```

## 测试

```bash
# 后端（需要独立的 PostgreSQL 测试库）
export TEST_DATABASE_URL='postgresql+psycopg://user:password@127.0.0.1:5432/fastapi_chat_test'
PYTHONPATH=.:tests uv run --with pytest pytest -q

# 前端（纯函数与模块逻辑）
node --test tests/*.test.js
```

测试会 `TRUNCATE` 该测试库的全部应用表并重置自增序列，必须使用与应用库独立的空测试库，禁止指向需要保留数据的数据库；应用与测试都不迁移旧 MySQL/SQLite 数据。

## 文档

- [docs/rag-environment.md](docs/rag-environment.md)：RAG 环境骨架、已实现环节与自检脚本
- `docs/superpowers/specs/`、`docs/superpowers/plans/`：会话持久化、日志后台、账本 Agent（已替换为食谱助手）、知识库预览、多知识库等设计与实施记录

## 已知限制

- 嵌入式 Qdrant 使用本地目录，同一路径同一时间只允许一个进程打开，不适用于多 worker 部署。
- 文档解析：md / pdf / docx / epub 走 Docling，`.txt` 直接按 UTF-8 读取；Docling 首次解析 PDF 时需联网下载版面等模型（缓存在 Hugging Face 缓存目录），后续复用。PDF 流水线默认走 CPU（`DOCLING_DEVICE` 可覆盖，例如 `cuda`），避免 macOS 上 MPS 崩溃。
- fastembed 首次调用需联网下载模型；离线环境需提前准备模型缓存。
- 聊天知识库检索固定使用向量 + BM25 的 RRF 混合检索，暂无相关性阈值或重排序。
- 页面与接口没有鉴权，适合本地学习与演示使用。
