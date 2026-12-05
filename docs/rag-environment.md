# RAG 环境骨架

日期：2026-12-04（2026-12-05 更新知识库预览）
状态：上传解析与切分接口、知识库预览页已就绪；完整 ingest/retrieve/answer 流程待实现

## 范围

已补齐上传解析、切分与知识库预览页；向量化与写入 Qdrant 仍为模拟，完整链路待实现。

| 环节 | 实现情况 |
| --- | --- |
| 文档解析 PDF / Word / TXT / Markdown | 可用：`app/rag/parsers.py` |
| 文本切分 Chunk Size / Overlap | 可用：固定长度 / 按换行 / 按段落，`app/rag/chunker.py` |
| Embedding 文本向量化 | 可用：`app/rag/embedding.py`（本地 fastembed） |
| 向量数据库 Qdrant | 可用：`app/rag/store.py`（嵌入式本地库） |
| 相似度检索 Similarity Search | 可用：`store.search()` |
| RAG 检索 + 上下文组装 + 生成 | **占位**：`app/rag/pipeline.py` 抛 `NotImplementedError` |

## 依赖

通过 `uv add` 安装（已写入 `pyproject.toml` / `uv.lock`）：

- `pypdf`：PDF 文本提取
- `python-docx`：Word（.docx）解析
- `qdrant-client`：向量库客户端，本地模式无需 Docker
- `fastembed` + `onnxruntime`：本地 embedding 推理

模型：`BAAI/bge-small-zh-v1.5`，512 维，ONNX。首次真正加载才下载（约 100MB），缓存在 `~/.cache/fastembed`。

## 配置项

在 `app/core/config.py` 中均有默认值，可用同名环境变量（`.env`）覆盖：

| 配置字段 | 环境变量 | 默认值 |
| --- | --- | --- |
| `rag_qdrant_path` | `RAG_QDRANT_PATH` | `.qdrant` |
| `rag_collection` | `RAG_COLLECTION` | `knowledge` |
| `rag_embed_model` | `RAG_EMBED_MODEL` | `BAAI/bge-small-zh-v1.5` |
| `rag_chunk_size` | `RAG_CHUNK_SIZE` | `800` |
| `rag_chunk_overlap` | `RAG_CHUNK_OVERLAP` | `100` |
| `rag_top_k` | `RAG_TOP_K` | `5` |

`.qdrant/` 已加入 `.gitignore`。

## 模块

```
app/rag/
  __init__.py
  parsers.py     parse_document(path) -> str          支持 .txt/.md/.markdown/.pdf/.docx
  chunker.py     split_text(text, *, size, overlap, mode, max_chunks)   fixed / line / paragraph
  embedding.py   get_embedder() / embed_texts() / embed_query()  懒加载 singleton
  store.py       get_client() / ensure_collection() / upsert() / search()
  pipeline.py    ingest_file() / retrieve() / answer()  占位，docstring 写了实现步骤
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
- 本地模式适合学习与单机实验；多进程/多实例部署时改为 Qdrant 服务端，只换 `get_client()` 的构造方式。
- 切分支持三种模式：`fixed` 字符窗口；`line` 按 `\n` 拆行；`paragraph` 按空行拆段。后两者先把相邻行/段合并到 Chunk Size 以内，单个行/段超长时再按字符窗口切分。
- 分隔符模式的 Overlap 按完整行/段回带，不把行/段切半；能装进预算的尾部单元才会重复。
- 当前网关没有 embedding 通道，因此不能复用 `.env` 里的 `BASE_URL` 做向量化。

## 知识库预览接口

知识库页的上传解析与切分已接真实后端；向量化与写入 Qdrant 仍为模拟。

| 接口 | 说明 |
| --- | --- |
| `POST /api/knowledge/upload` | multipart 上传，返回 `{name, chars, text}`；上限 10MB，支持 txt/md/pdf/docx |
| `POST /api/knowledge/split` | `{text, mode, size, overlap}`，返回块列表 `{index, chars, text}`；单次最多 10000 块 |

## 下一步

按 `app/rag/pipeline.py` 的注释补全：

1. `ingest_file`：解析 → 切分 → 向量化 → 写入 Qdrant（payload 带 `source` 与 `text`）
2. `retrieve`：问题向量化 → `store.search` → 转成 `{text, source, score}`
3. `answer`：拼接上下文 → 调 `app/service/llm.py` 生成答案
