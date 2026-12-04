# RAG 环境骨架

日期：2026-12-04
状态：环境已就绪，完整 ingest/retrieve/answer 流程待实现

## 范围

本次只搭环境，不接入聊天、不加接口和页面，也不实现完整链路。

| 环节 | 实现情况 |
| --- | --- |
| 文档解析 PDF / Word / TXT / Markdown | 可用：`app/rag/parsers.py` |
| 文本切分 Chunk Size / Overlap | 可用：`app/rag/chunker.py` |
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
  chunker.py     split_text(text, size, overlap)      字符窗口 + 重叠，overlap 必须 < size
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
- 切分按字符窗口，不保证句子边界；需要更精细切分时替换 `split_text()` 的实现即可。
- 当前网关没有 embedding 通道，因此不能复用 `.env` 里的 `BASE_URL` 做向量化。

## 下一步

按 `app/rag/pipeline.py` 的注释补全：

1. `ingest_file`：解析 → 切分 → 向量化 → 写入 Qdrant（payload 带 `source` 与 `text`）
2. `retrieve`：问题向量化 → `store.search` → 转成 `{text, source, score}`
3. `answer`：拼接上下文 → 调 `app/service/llm.py` 生成答案
