# RAG 环境骨架

日期：2026-12-04（2026-12-06 更新检索、知识条目与多知识库）
状态：上传解析、切分、向量化、入库、检索、条目浏览/删除/清空、多知识库管理接口与知识库预览页已就绪；answer 待实现

## 范围

页面链路（上传 → 切分 → 向量化 → 写入 Qdrant）已全部真实执行；知识库按 Qdrant 集合隔离，检索与条目操作只作用于当前库。生成（answer）待实现。

| 环节 | 实现情况 |
| --- | --- |
| 文档解析 PDF / Word / TXT / Markdown / EPUB | 可用：`app/rag/parsers.py`，md/pdf/docx/epub 由 Docling 转为 Markdown，txt 直接读取 |
| 文本切分 Chunk Size / Overlap | 可用：固定长度 / 按换行 / 按段落，`app/rag/chunker.py` |
| Embedding 文本向量化 | 可用：`app/rag/embedding.py`（本地 fastembed），已接入预览页 |
| 向量数据库 Qdrant | 可用：`app/rag/store.py`（嵌入式本地库），已接入预览入库 |
| 相似度检索 Similarity Search | 可用：`store.search()` |
| RAG 检索 retrieve | 可用：`pipeline.retrieve(..., collection=)`，已接入 `POST /api/knowledge/bases/{name}/search` |
| 知识条目浏览 | 可用：`store.list_points()` / `store.count_points()`，已接入 `GET /api/knowledge/bases/{name}/items` |
| 知识条目删除 / 清空 | 可用：`store.delete_points()` / `store.clear_points()`，已接入 `DELETE /api/knowledge/bases/{name}/items[/{id}]` |
| 多知识库管理 | 可用：`store.list_collections()` / `create_collection()` / `drop_collection()` / `collection_exists()`，已接入 `GET/POST /api/knowledge/bases` 与 `DELETE /api/knowledge/bases/{name}` |
| RAG 上下文组装 + 生成 answer | **占位**：`pipeline.answer()` 抛 `NotImplementedError` |

## 依赖

通过 `uv add` 安装（已写入 `pyproject.toml` / `uv.lock`）：

- `docling`：PDF / Word / Markdown / EPUB 解析，统一导出 Markdown
- `python-docx`：测试中构造 .docx 样例（Docling 的 DOCX 后端也依赖它）
- `qdrant-client`：向量库客户端，本地模式无需 Docker
- `fastembed` + `onnxruntime`：本地 embedding 推理

`uv` 约束 `opencv-python-headless<5.1`：5.1 的 macOS wheel 要求 macOS 15+，macOS 14 会回退源码编译并失败。

Docling 首次解析 PDF 会联网下载版面/表格等模型到 Hugging Face 缓存目录；后续复用。PDF 流水线默认使用 CPU（通过环境变量 `DOCLING_DEVICE` 可覆盖，如 `cuda`），因为 macOS 上自动选择的 MPS 会触发 torch 崩溃。仅解析 md/docx/epub 时使用无模型后端，不下载模型。

模型：`BAAI/bge-small-zh-v1.5`，512 维，ONNX。首次真正加载才下载（约 100MB），缓存在 `~/.cache/fastembed`。

## 配置项

在 `app/core/config.py` 中均有默认值，可用同名环境变量（`.env`）覆盖：

| 配置字段 | 环境变量 | 默认值 |
| --- | --- | --- |
| `rag_qdrant_path` | `RAG_QDRANT_PATH` | `.qdrant` |
| `rag_collection` | `RAG_COLLECTION` | `knowledge`（缺省库名，仅脚本与旧调用兼容） |
| `rag_embed_model` | `RAG_EMBED_MODEL` | `BAAI/bge-small-zh-v1.5` |
| `rag_chunk_size` | `RAG_CHUNK_SIZE` | `800` |
| `rag_chunk_overlap` | `RAG_CHUNK_OVERLAP` | `400`（默认 Size 的 50%） |
| `rag_top_k` | `RAG_TOP_K` | `5` |

`.qdrant/` 已加入 `.gitignore`。

## 模块

```
app/rag/
  __init__.py
  parsers.py     parse_document(path) -> str          支持 .txt/.md/.markdown/.pdf/.docx/.epub（Docling 懒加载复用）
  chunker.py     split_text(text, *, size, overlap, mode, max_chunks)   fixed / line / paragraph
  embedding.py   get_embedder() / embed_texts() / embed_query()  懒加载 singleton
  store.py       get_client() / list_collections() / create_collection() / drop_collection() / collection_exists() / ensure_collection()
                 upsert() / search() / list_points() / count_points() / delete_points() / clear_points()   均支持 collection= 指定库
  pipeline.py    ingest_file() / retrieve(..., collection=) / answer()   ingest_file 与 answer 仍占位
```

## 验证命令

```bash
# 单元测试（解析、切分、本地 Qdrant 写查，不下载模型）
uv run --with pytest python -m pytest -q

# 前端回归
node --test tests/*.test.js

# 环境自检：会加载模型并做一次真实向量化 + 检索打分
uv run python scripts/rag_env_check.py
```

模型下载慢时：

```bash
HF_ENDPOINT=https://hf-mirror.com uv run python scripts/rag_env_check.py
```

## 注意事项

- 嵌入式 Qdrant 同一路径同一时间只允许一个进程打开；跑自检脚本前先停掉占用 `.qdrant/` 的服务。
- Docling 首次导入较慢（含 torch）；`parsers.py` 延迟到首次解析非 txt 文件时才导入并复用同一个 `DocumentConverter` 实例。
- PDF 首次解析会下载 Docling 模型，需联网；下载慢时可设置 `HF_ENDPOINT=https://hf-mirror.com`。
- 本地模式适合学习与单机实验；多进程/多实例部署时改为 Qdrant 服务端，只换 `get_client()` 的构造方式。
- 切分支持三种模式：`fixed` 字符窗口；`line` 按 `\n` 拆行；`paragraph` 按空行拆段。后两者先把相邻行/段合并到 Chunk Size 以内，单个行/段超长时再按字符窗口切分。
- 分隔符模式的 Overlap 按完整行/段回带，不把行/段切半；能装进预算的尾部单元才会重复。
- 当前网关没有 embedding 通道，因此不能复用 `.env` 里的 `BASE_URL` 做向量化。
- 库名即 Qdrant 集合名：`strip` 后 1–32 字符，禁止 `/` 与控制字符；允许中文、空格、点号；重名创建返回 409。
- 删除知识库会删掉其中全部块，不可恢复；切换到别的库不影响已在「待入库文件」队列中的文件，入库写入切换后的当前库。

## 知识库预览接口

知识库页的上传解析、切分、向量化、写入 Qdrant、检索与知识条目面板均已接真实后端，检索区与条目面板在页面底部。详情页顶部提供「改名」「召回」「查看全部条目」快捷入口：改名就地提交并更新地址栏；条目区支持分页「加载更多」以及按每页 100 条拉取全部条目。

| 接口 | 说明 |
| --- | --- |
| `GET /api/knowledge/bases` | 列出知识库与块数：`{bases:[{name, count}]}` |
| `POST /api/knowledge/bases` | `{name}`，创建空库；重名 409，非法名 422 |
| `POST /api/knowledge/bases/{name}/rename` | `{name}`，改名为新名称；本地 Qdrant 通过新建集合、迁移点、删除旧集合实现，保留点的 id/向量/payload；重名 409，新名称非法 422 |
| `DELETE /api/knowledge/bases/{name}` | 删除整个库，返回 `{deleted: n}`（删前块数）；不存在 404 |
| `POST /api/knowledge/bases/{name}/ingest` | 把 `/embed` 返回的点写入指定库 |
| `POST /api/knowledge/bases/{name}/search` | 只检索指定库，返回 `{count, hits}` |
| `GET /api/knowledge/bases/{name}/items` | 指定库的块列表，游标分页 |
| `DELETE /api/knowledge/bases/{name}/items` | 清空指定库，保留集合 |
| `DELETE /api/knowledge/bases/{name}/items/{id}` | 删除指定库的单个块 |
| `POST /api/knowledge/upload` | 上传解析（与库无关） |
| `POST /api/knowledge/split` | 切分（与库无关） |
| `POST /api/knowledge/embed` | 向量化（与库无关） |
| `POST /api/knowledge/embed/stream` | 流式向量化（与库无关）：每批 16 块推送 NDJSON `progress` 事件，最后推送包含 `chunks` 的 `done` 事件；失败推送 `error` 事件。知识库页入库流程用该接口驱动向量化进度条 |

作用域接口在库不存在时统一返回 404 `知识库不存在`；`upload` / `split` / `embed` 路径与行为保持不变。

## 下一步

`app/rag/pipeline.py` 中仍待补全：

1. `answer`：拼接上下文 → 调 `app/service/llm.py` 生成答案
2. `ingest_file`：面向文件路径的脚本入口仍为占位，如后续需要命令行入库再补

入库点的 id 由 `source#index` 生成稳定 UUID：同名文件重复入库会覆盖同一块；文件变短时旧的多余块不会自动删除。条目面板按点 id 游标排序，展示顺序不保证按块序号；每行会标出所属块号。

条目面板支持每行 `×` 删除单块，以及头部「清空全部」（二次确认，删光所有块但保留集合）。删除或清空后检索结果会被清掉并提示重新检索，因为其中可能包含已删除的内容。
