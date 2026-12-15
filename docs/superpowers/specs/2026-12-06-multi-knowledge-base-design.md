# 多知识库设计

日期：2026-12-06
状态：已实现（2026-12-15）
关联文档：`docs/rag-environment.md`

## 背景

当前 RAG 只有一个知识库，集合名由 `config.rag_collection` 固定（默认 `knowledge`），`app/rag/store.py` 的所有函数隐式作用在这个集合上，页面也没有库的概念。

目标是把知识库拆成多个：用户可以新建知识库、把文件入库到指定库、只检索当前库，并能删除整个库。现有 `knowledge` 集合保留为普通库，数据不迁移。

## 目标

- 知识库 = 一个 Qdrant 集合，名称即集合名。
- 支持列出、新建、删除知识库；新建后可向该库上传/切分/向量化/入库。
- 检索、条目列表、条目删除/清空都只作用于当前选中的库。
- 现有 `knowledge` 集合作为普通库出现在列表里，数据不迁移。
- 不新增外部依赖，仍使用本地 fastembed + 嵌入式 Qdrant。

## 非目标

- 不支持重命名知识库（需要迁移数据，暂不做）。
- 不支持跨库检索（"全部知识库"），检索只看当前库。
- 不引入权限、多用户隔离。
- 不改 `upload` / `split` / `embed` 的职责，它们与具体库无关。

## 数据模型与命名

### 集合即知识库

- 每个知识库对应 Qdrant 中的同名集合。
- 集合的向量配置沿用现有 `VectorParams(size=EMBED_DIM, distance=COSINE)`。

### 名称规则

用户输入的名称经过以下处理：

1. 前后空白 `strip` 后作为最终名称；前端与服务端都做 `strip`，以后端结果为准。
2. 长度 1–32。
3. 不允许包含 `/`（路径分隔符）与控制字符。
4. 允许中文、空格、点号等字符；本地 Qdrant 实测支持（`中文库`、`知识 库`、`a.b` 均可创建）。
5. 名称区分大小写；已存在同名集合时创建返回 409。

### 默认库

- `config.rag_collection`（默认 `knowledge`）不再具有特殊性，只是现存集合之一。
- 它作为普通库出现在列表中，可添加、检索、删块、清空，也可整个删除。
- 不提供启动迁移或自动重建逻辑：删掉后不会自动恢复。

## Store 层

`app/rag/store.py` 的所有公开函数增加可选参数 `collection: str | None = None`：

- `None` 表示使用 `config.rag_collection`，保持脚本（如 `scripts/rag_env_check.py`）与既有单元测试兼容。
- API 层始终显式传入库名。

新增函数：

| 函数 | 行为 |
| --- | --- |
| `list_collections() -> list[str]` | 返回 Qdrant 中所有集合名 |
| `create_collection(name: str) -> None` | 创建集合；已存在时抛 `ValueError`，由 API 转 409 |
| `drop_collection(name: str) -> bool` | 删除集合，返回是否删到；API 先 `count` 再调用，以便返回删前块数 |

调整现有函数：

- `ensure_collection(collection=None)`：只确保指定集合存在，不创建别的集合。
- `upsert` / `search` / `count_points` / `list_points` / `delete_points` / `clear_points`：全部接受 `collection` 参数。
- 不再为 API 请求隐式建库：API 处理作用域请求前先检查集合是否存在，不存在返回 404。
- 单条删除、清空全部、游标分页的语义保持不变，只是作用域变成指定集合。

`app/rag/pipeline.py`：

- `retrieve(question, *, top_k=None, collection=None)`，把库名透传给 `search`。
- 缺省仍为默认库；不负责建库或校验存在性（由 API 层校验）。

## HTTP 接口

所有知识库相关接口挂在 `/api/knowledge` 下。库名作为路径参数，前端用 `encodeURIComponent` 编码。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/bases` | 返回 `{bases: [{name, count}]}`，逐个 `count` |
| `POST` | `/bases` | body `{name}`，创建空库，返回 `{name, count: 0}`；重名 409，非法名 422 |
| `DELETE` | `/bases/{name}` | 删除整个集合，返回 `{deleted: n}`，n 为删前块数；不存在 404 |
| `POST` | `/bases/{name}/ingest` | 原 ingest 语义，写入指定库；库不存在 404 |
| `POST` | `/bases/{name}/search` | 原 search 语义，只检索指定库；库不存在 404 |
| `GET` | `/bases/{name}/items` | 原列表语义；库不存在 404 |
| `DELETE` | `/bases/{name}/items` | 清空当前库全部块；库不存在 404 |
| `DELETE` | `/bases/{name}/items/{id}` | 删除当前库的单个块；id 不存在或非 UUID 404；库不存在 404 |

保持不变：

- `POST /api/knowledge/upload`
- `POST /api/knowledge/split`
- `POST /api/knowledge/embed`

响应模型新增：

- `BaseInfo {name: str, count: int}`
- `BaseListResult {bases: list[BaseInfo]}`
- `CreateBaseRequest {name: str}`（Pydantic 校验名称规则）
- `DeleteResult` 复用（`{deleted: int}`）

`ingest` 响应中的 `collection` 字段填当前库名。

## 页面

知识库功能拆成多个页面，不再在单页里混排知识库管理与入库/检索操作。

| 页面 | 路径 | 职责 |
| --- | --- | --- |
| 知识库列表页 | `/knowledge` | 只展示所有知识库集合 |
| 新建知识库页 | `/knowledge/new` | 填写名称后直接创建并进入编辑页面 |
| 单个知识库工作页 | `/knowledge/base/{name}` | 编辑页面，按步骤完成上传、切分、入库、检索与条目管理，并可删除当前库 |

### 知识库列表页（`/knowledge`）

- 以卡片列表展示所有知识库集合，每张卡片显示 `名称` 与 `N 块`，点击进入 `/knowledge/base/{name}`。
- 页面右上角提供「新建知识库」链接，跳转 `/knowledge/new`。
- 没有任何集合时，列表隐藏，改为空态提示「还没有知识库集合」与「创建知识库」链接。
- 加载中显示「正在加载知识库…」；加载失败在错误行提示。
- 列表页不包含上传、检索、条目、创建向导或删除操作。

### 新建知识库页（`/knowledge/new`）

- 单页表单：输入知识库名称，提供「返回列表」与「创建并进入」按钮。
- 点击「创建并进入」或按 Enter 时先做前端名称校验，失败在错误行提示。
- 创建成功后直接跳转到 `/knowledge/base/{name}`（该库的编辑页面）。
- 请求进行中禁用输入框与按钮；创建失败时停留在当前页并展示服务端错误（如 409 重名）。

### 单个知识库工作页（`/knowledge/base/{name}`）

- 顶部显示当前库名、块数、「返回知识库列表」与「删除当前库」按钮。
- 库不存在时显示 `知识库不存在` 错误，条目区提示，并禁用操作。
- 编辑区按步骤划分，顶部步骤条可点击切换，底部提供「上一步」「下一步」；切换步骤不中断已在上传、切分或入库的任务：
  1. **选择文档**：拖拽或点击选择文件（PDF、Word、TXT、Markdown）；上传后在该步骤展示「已上传文件」列表（文件名、大小、解析状态、块数、进度）并提供单文件移除与清空。
  2. **切分参数**：切分方式、Chunk Size、Chunk Overlap。
  3. **预览入库**：当前选中文件的预览与切分结果、开始入库及汇总；可在「选择文档」步骤的文件列表中切换预览文件。
  4. **检索与条目**：检索表单与知识条目列表（刷新、加载更多、单条删除、清空全部）。
- 所有请求固定作用于 URL 中的库名。
- 删除确认文案：`确定删除知识库「X」？其中 N 块将一并删除，不可撤销。`；删除成功后返回 `/knowledge`。
- 条目面板的单条删除 `×`、清空全部、刷新、加载更多全部保留，请求路径带当前库名。
- 删除/清空后仍会清空检索结果并提示「知识库已变更，请重新检索」。
- 入库运行或上传中禁用删除当前库；删除当前库成功后块数、检索结果与条目视图一并重置。

## 错误处理

| 场景 | 行为 |
| --- | --- |
| 库不存在（作用域接口） | 404 `知识库不存在`；前端刷新库列表并提示 |
| 创建重名 | 409 `知识库已存在` |
| 名称非法 | 422，Pydantic 消息经现有 `readError` 展示 |
| 删除不存在的库 | 404 |
| 删除不存在的块 | 404 `知识条目不存在` |
| 切换库时的过期响应 | `baseToken` 校验后丢弃，不渲染 |
| 入库过程中库被删除 | 该文件标记「入库失败」并展示 404 信息，不影响其他文件 |
| 工作页 URL 指向不存在的库 | 页面显示 `知识库不存在` 错误并禁用操作 |

## 测试

### Python

- store：
  - 创建、列出、删除多个集合；
  - 向 A 库写入不影响 B 库；
  - 计数、分页、单条删除、清空按库隔离；
  - 缺省 `collection=None` 仍指向默认库（脚本兼容）。
- schema：名称 strip、空名、超长、含 `/`、控制字符。
- API：
  - bases 列表含默认库与计数；
  - 创建成功 / 409 / 422；
  - 删除返回块数、404；
  - 所有作用域接口对未知库返回 404；
  - 两个库分别 ingest 后，items 与 search 结果互不串；
  - 默认 `knowledge` 出现在列表中。

### 前端纯函数（node:test）

- `buildBasePath(name)`：正确编码中文/空格，生成 `/api/knowledge/bases/<encoded>` 前缀。
- `validateBaseName(name)`：空、超长、含 `/`、控制字符的报错文案。
- `baseDeleteConfirmText(name, count)`：带库名与块数。
- `clampStep(step, total)`：步骤序号限制在 1–total。
- 库选项标签格式 `名称（N 块）`。

### 浏览器端到端

隔离端口 + 临时 Qdrant：

1. 新建 A、B 两个库；
2. 分别入库不同内容的块；
3. 切换 A/B，确认条目列表与检索结果相互隔离；
4. 删除 A，确认 B 与默认库不受影响；
5. 删除剩余库，确认进入空态（仅新建可用）；
6. 检查控制台无报错、作用域请求全部 200/404 符合预期。

## 兼容与迁移

- 现有 `knowledge` 集合无需迁移，自动作为普通库出现。
- `RAG_COLLECTION` 配置保留，仅作为 store/pipeline 缺省库名。
- 现有脚本与单元测试通过 `collection=None` 继续工作。
- 前端是唯一 API 调用方，允许旧作用域路径被移除。

## 风险与注意事项

- 嵌入式 Qdrant 同一路径同一时间只允许一个进程打开；验证需停掉占用 `.qdrant` 的服务或使用临时路径。
- 库名允许空格/中文，路径参数必须编码；服务端路径参数需先解码再校验。
- 逐个库 `count` 在库很多时会变慢；演示规模可接受，后续可加缓存。
- 删库是不可恢复操作，必须二次确认并显示块数。
