# 知识库上传预览与切分模式 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 `/knowledge` 页面的上传解析与切分变成真实后端执行，并支持三种切分方式与参数联动预览；向量化与 Qdrant 写入仍保持模拟。

**Architecture:** 后端在现有 `app/rag/chunker.py` / `parsers.py` 上扩展，新增 `/api/knowledge/upload`（解析一次返回纯文本）与 `/api/knowledge/split`（接收文本与参数，返回块列表）。前端上传后保存文本，选文件或改参数时只请求切分接口，用请求序号丢弃过期响应；入库动画沿用现有流程，但块数来自真实切分。

**Tech Stack:** FastAPI + Pydantic v2 + pypdf/python-docx；原生 JS（fetch、FormData）；pytest + FastAPI TestClient；node:test。

---

## 文件结构

| 文件 | 职责 |
| --- | --- |
| `app/rag/chunker.py` | 三种切分模式的唯一实现 |
| `app/rag/parsers.py` | 新增从 bytes 解析（临时文件中转） |
| `app/schema/knowledge.py` | 上传/切分接口的请求与响应模型 |
| `app/api/knowledge.py` | 上传与切分两个接口 |
| `app/main.py` | 注册 `knowledge` 路由 |
| `app/templates/knowledge.html` | 新增切分方式下拉框与预览面板 |
| `app/static/knowledge.js` | 上传、选中、防抖切分、预览、入库模拟 |
| `app/static/knowledge.css` | 队列选中态、预览两栏与块卡片样式 |
| `tests/test_rag_env.py` | 切分模式与 `parse_bytes` 测试 |
| `tests/test_knowledge_api.py` | 上传/切分接口测试 |
| `tests/knowledge.test.js` | 前端纯函数测试 |
| `docs/rag-environment.md` | 切分与预览接口说明 |

**提交纪律：** 仓库里存在一个与本任务无关的未提交改动 `app/agents/general/agent.py`。每次提交只 `git add` 本节列出的文件，禁止 `git add -A` / `git add .`。

---

### Task 1: 切分器支持固定长度 / 按换行 / 按段落

**Files:**
- Modify: `app/rag/chunker.py`（整体替换）
- Test: `tests/test_rag_env.py`（追加测试）

- [ ] **Step 1: 追加失败测试**

在 `tests/test_rag_env.py` 末尾追加：

```python
def test_split_text_line_mode_merges_short_lines():
    assert split_text("aaaa\nbbbb\ncccc", size=10, overlap=0, mode="line") == [
        "aaaa\nbbbb",
        "cccc",
    ]


def test_split_text_line_mode_drops_blank_lines():
    assert split_text("a\n\n\n  \nb\nc", size=3, overlap=0, mode="line") == ["a\nb", "c"]


def test_split_text_paragraph_mode_merges_short_paragraphs():
    text = "P1 line1\nline2\n\nP2\n\nP3"
    assert split_text(text, size=20, overlap=0, mode="paragraph") == [
        "P1 line1\nline2\n\nP2",
        "P3",
    ]


def test_split_text_paragraph_mode_hard_splits_long_paragraph():
    assert split_text("0123456789\n\nAB", size=4, overlap=1, mode="paragraph") == [
        "0123",
        "3456",
        "6789",
        "AB",
    ]


def test_split_text_separator_mode_carries_back_whole_lines():
    assert split_text("aaaa\nbbbb\ncccc", size=10, overlap=4, mode="line") == [
        "aaaa\nbbbb",
        "bbbb\ncccc",
    ]


def test_split_text_rejects_unknown_mode():
    with pytest.raises(ValueError):
        split_text("abc", size=4, overlap=1, mode="sentence")
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --with pytest python -m pytest tests/test_rag_env.py -q`

Expected: 新测试报 `TypeError: split_text() got an unexpected keyword argument 'mode'`，其余旧测试通过。

- [ ] **Step 3: 实现切分模式**

把 `app/rag/chunker.py` 整体替换为：

```python
import re

from ..core.config import config

_MODES = {"fixed", "line", "paragraph"}


def split_text(
    text: str,
    *,
    size: int | None = None,
    overlap: int | None = None,
    mode: str = "fixed",
) -> list[str]:
    """按固定长度、换行或段落切分文本。

    size/overlap 缺省时读 config.rag_chunk_size / config.rag_chunk_overlap。
    分隔符模式先拆行/段，再把相邻单元合并到 size 以内；超长单元退回定长切分。
    """
    size = config.rag_chunk_size if size is None else size
    overlap = config.rag_chunk_overlap if overlap is None else overlap
    if size <= 0:
        raise ValueError("size 必须大于 0")
    if overlap < 0 or overlap >= size:
        raise ValueError("overlap 必须满足 0 <= overlap < size")
    if mode not in _MODES:
        raise ValueError("mode 必须为 fixed/line/paragraph")

    if not text.strip():
        return []
    if mode == "fixed":
        return _split_fixed(text.strip(), size, overlap)
    return _split_by_units(text, mode, size, overlap)


def _split_fixed(text: str, size: int, overlap: int) -> list[str]:
    step = size - overlap
    chunks: list[str] = []
    for start in range(0, len(text), step):
        chunk = text[start : start + size]
        # 尾部剩余长度不超过 overlap 时，全被上一块覆盖，不重复收尾
        if chunks and chunk in chunks[-1]:
            continue
        chunks.append(chunk)
    return chunks


def _split_units(text: str, mode: str) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if mode == "line":
        raw = text.split("\n")
    else:
        raw = re.split(r"\n\s*\n", text)
    return [unit for unit in raw if unit.strip()]


def _carry_back(
    units: list[str], overlap: int, size: int, next_unit: str, join: str
) -> list[str]:
    carried: list[str] = []
    for unit in reversed(units):
        candidate = [unit, *carried]
        if len(join.join(candidate)) > overlap:
            break
        if len(join.join([*candidate, next_unit])) > size:
            break
        carried = candidate
    return carried


def _split_by_units(text: str, mode: str, size: int, overlap: int) -> list[str]:
    join = "\n" if mode == "line" else "\n\n"
    built: list[list[str] | str] = []
    current: list[str] = []
    for unit in _split_units(text, mode):
        if len(unit) > size:
            if current:
                built.append(current)
                current = []
            built.extend(_split_fixed(unit, size, overlap))
            continue
        if current and len(join.join([*current, unit])) > size:
            built.append(current)
            current = _carry_back(current, overlap, size, unit, join)
        current.append(unit)
    if current:
        built.append(current)
    return [chunk if isinstance(chunk, str) else join.join(chunk) for chunk in built]
```

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --with pytest python -m pytest tests/test_rag_env.py -q`

Expected: 全部 PASS。

- [ ] **Step 5: 提交**

```bash
git add app/rag/chunker.py tests/test_rag_env.py
git commit -m "Add separator-aware chunking modes"
```

---

### Task 2: 从 bytes 解析上传文件

**Files:**
- Modify: `app/rag/parsers.py`
- Test: `tests/test_rag_env.py`（追加测试）

- [ ] **Step 1: 追加失败测试**

先把 `tests/test_rag_env.py` 的导入行改为：

```python
from app.rag.parsers import parse_bytes, parse_document
```

再把现有 `test_parse_docx` 的断言改成空行分段：

```python
    assert parse_document(path) == "第一段\n\n第二段"
```

然后在文件末尾追加：

```python
def test_parse_bytes_txt():
    data = "第一行\n第二行".encode("utf-8")

    assert parse_bytes("note.txt", data) == "第一行\n第二行"


def test_parse_bytes_rejects_unsupported_suffix():
    with pytest.raises(ValueError):
        parse_bytes("note.csv", b"a,b")
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --with pytest python -m pytest tests/test_rag_env.py -q`

Expected: `ImportError: cannot import name 'parse_bytes'`。

- [ ] **Step 3: 实现 `parse_bytes`**

把 `app/rag/parsers.py` 整体替换为：

```python
import tempfile
from pathlib import Path

from docx import Document
from pypdf import PdfReader

SUPPORTED_SUFFIXES = {".txt", ".md", ".markdown", ".pdf", ".docx"}


def parse_document(path: str | Path) -> str:
    """把 txt/markdown/pdf/docx 解析成纯文本。"""
    file = Path(path)
    suffix = file.suffix.lower()
    if suffix in {".txt", ".md", ".markdown"}:
        return file.read_text(encoding="utf-8")
    if suffix == ".pdf":
        return "\n".join(
            page.extract_text() or "" for page in PdfReader(str(file)).pages
        )
    if suffix == ".docx":
        paragraphs = [
            paragraph.text
            for paragraph in Document(str(file)).paragraphs
            if paragraph.text.strip()
        ]
        return "\n\n".join(paragraphs)
    raise ValueError(f"不支持的文件类型：{suffix or '(无后缀)'}")


def parse_bytes(filename: str, data: bytes) -> str:
    """把上传的 bytes 落到同后缀临时文件后复用 parse_document。"""
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(f"不支持的文件类型：{suffix or '(无后缀)'}")

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temp:
        temp.write(data)
        temp_path = Path(temp.name)
    try:
        return parse_document(temp_path)
    finally:
        temp_path.unlink(missing_ok=True)
```

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --with pytest python -m pytest tests/test_rag_env.py -q`

Expected: 全部 PASS。

- [ ] **Step 5: 提交**

```bash
git add app/rag/parsers.py tests/test_rag_env.py
git commit -m "Parse uploaded files from bytes"
```

---

### Task 3: 上传与切分接口

**Files:**
- Create: `app/schema/knowledge.py`
- Create: `app/api/knowledge.py`
- Create: `tests/test_knowledge_api.py`
- Modify: `app/main.py:8-29`

- [ ] **Step 1: 写失败测试**

创建 `tests/test_knowledge_api.py`：

```python
from fastapi.testclient import TestClient

from app.api import knowledge
from app.main import app

client = TestClient(app)


def test_upload_txt_returns_parsed_text():
    response = client.post(
        "/api/knowledge/upload",
        files={"file": ("note.txt", "第一行\n第二行".encode("utf-8"), "text/plain")},
    )

    assert response.status_code == 200
    assert response.json() == {
        "name": "note.txt",
        "chars": 7,
        "text": "第一行\n第二行",
    }


def test_upload_rejects_unsupported_suffix():
    response = client.post(
        "/api/knowledge/upload",
        files={"file": ("note.csv", b"a,b", "text/csv")},
    )

    assert response.status_code == 415


def test_upload_rejects_oversized_file(monkeypatch):
    monkeypatch.setattr(knowledge, "MAX_UPLOAD_BYTES", 8)

    response = client.post(
        "/api/knowledge/upload",
        files={"file": ("note.txt", b"0123456789", "text/plain")},
    )

    assert response.status_code == 413


def test_upload_rejects_broken_docx():
    response = client.post(
        "/api/knowledge/upload",
        files={
            "file": (
                "note.docx",
                b"not a zip",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )

    assert response.status_code == 400
    assert "解析失败" in response.json()["detail"]


def test_split_line_mode():
    response = client.post(
        "/api/knowledge/split",
        json={"text": "aaaa\nbbbb\ncccc", "mode": "line", "size": 10, "overlap": 0},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["chunk_count"] == 2
    assert data["char_count"] == 14
    assert [item["text"] for item in data["chunks"]] == ["aaaa\nbbbb", "cccc"]


def test_split_empty_text():
    response = client.post(
        "/api/knowledge/split",
        json={"text": "  \n ", "mode": "fixed", "size": 4, "overlap": 1},
    )

    assert response.status_code == 200
    assert response.json()["chunk_count"] == 0
    assert response.json()["chunks"] == []


def test_split_rejects_bad_overlap():
    response = client.post(
        "/api/knowledge/split",
        json={"text": "abc", "mode": "fixed", "size": 4, "overlap": 4},
    )

    assert response.status_code == 422


def test_split_rejects_unknown_mode():
    response = client.post(
        "/api/knowledge/split",
        json={"text": "abc", "mode": "sentence", "size": 4, "overlap": 1},
    )

    assert response.status_code == 422


def test_split_rejects_too_many_chunks(monkeypatch):
    monkeypatch.setattr(knowledge, "MAX_SPLIT_CHUNKS", 3)

    response = client.post(
        "/api/knowledge/split",
        json={"text": "abcdef", "mode": "fixed", "size": 1, "overlap": 0},
    )

    assert response.status_code == 400
    assert "块数" in response.json()["detail"]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --with pytest python -m pytest tests/test_knowledge_api.py -q`

Expected: 导入 `app.api.knowledge` 失败（ModuleNotFoundError）。

- [ ] **Step 3: 创建请求/响应模型**

创建 `app/schema/knowledge.py`：

```python
from typing import Literal

from pydantic import BaseModel, Field, model_validator

ChunkMode = Literal["fixed", "line", "paragraph"]


class UploadResult(BaseModel):
    name: str
    chars: int
    text: str


class ChunkItem(BaseModel):
    index: int
    chars: int
    text: str


class SplitRequest(BaseModel):
    text: str
    mode: ChunkMode = "fixed"
    size: int = Field(ge=1)
    overlap: int = Field(ge=0)

    @model_validator(mode="after")
    def _overlap_less_than_size(self):
        if self.overlap >= self.size:
            raise ValueError("overlap 必须小于 size")
        return self


class SplitResult(BaseModel):
    mode: ChunkMode
    size: int
    overlap: int
    char_count: int
    chunk_count: int
    chunks: list[ChunkItem]
```

- [ ] **Step 4: 创建接口**

创建 `app/api/knowledge.py`：

```python
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from ..rag.chunker import split_text
from ..rag.parsers import SUPPORTED_SUFFIXES, parse_bytes
from ..schema.knowledge import SplitRequest, SplitResult, UploadResult

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_SPLIT_CHUNKS = 10000


@router.post("/upload", response_model=UploadResult)
async def upload(file: UploadFile = File(...)):
    name = file.filename or ""
    suffix = Path(name).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise HTTPException(
            status_code=415, detail=f"不支持的文件类型：{suffix or '(无后缀)'}"
        )

    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="文件超过 10MB 上限")

    try:
        text = await run_in_threadpool(parse_bytes, name, data)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"解析失败：{exc}") from None

    return {"name": name, "chars": len(text), "text": text}


@router.post("/split", response_model=SplitResult)
def split(body: SplitRequest):
    try:
        chunks = split_text(
            body.text, size=body.size, overlap=body.overlap, mode=body.mode
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    if len(chunks) > MAX_SPLIT_CHUNKS:
        raise HTTPException(
            status_code=400, detail="切分块数超过 10000，请增大 Chunk Size"
        )

    return {
        "mode": body.mode,
        "size": body.size,
        "overlap": body.overlap,
        "char_count": len(body.text),
        "chunk_count": len(chunks),
        "chunks": [
            {"index": index, "chars": len(text), "text": text}
            for index, text in enumerate(chunks)
        ],
    }
```

- [ ] **Step 5: 注册路由**

修改 `app/main.py`：

```python
from app.api import admin, api, chat, knowledge, session
```

并在 `app.include_router(api.router)` 之前加一行：

```python
app.include_router(knowledge.router)
```

- [ ] **Step 6: 运行测试确认通过**

Run: `uv run --with pytest python -m pytest tests/test_knowledge_api.py -q`

Expected: 9 个测试全部 PASS。

- [ ] **Step 7: 提交**

```bash
git add app/schema/knowledge.py app/api/knowledge.py app/main.py tests/test_knowledge_api.py
git commit -m "Expose knowledge upload and split endpoints"
```

---

### Task 4: 预览页面结构与样式

**Files:**
- Modify: `app/templates/knowledge.html`（整体替换）
- Modify: `app/static/knowledge.css`

- [ ] **Step 1: 替换页面模板**

把 `app/templates/knowledge.html` 整体替换为：

```html
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>知识库 · FastAPI Study</title>
  <link rel="stylesheet" href="{{ url_for('static', path='/knowledge.css') }}">
</head>
<body>
  <div class="kb">
    <header class="kb-header">
      <div class="brand">
        <span class="brand-dot" aria-hidden="true"></span>
        <h1>知识库</h1>
        <span class="badge">预览 · 真实解析</span>
      </div>
      <nav class="kb-nav" aria-label="页面导航">
        <a href="/">对话</a>
        <a href="/admin">调用日志</a>
      </nav>
    </header>

    <p class="demo-note">
      上传解析与切分由后端真实执行；向量化与写入 Qdrant 仍为模拟。
    </p>

    <section class="panel" aria-labelledby="upload-title">
      <h2 id="upload-title">1 · 选择文档</h2>
      <div id="dropzone" class="dropzone" tabindex="0" role="button" aria-describedby="drop-hint">
        <input id="file-input" type="file" accept=".pdf,.docx,.txt,.md,.markdown" multiple hidden>
        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5M5 15v3a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-3"
                stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        <p class="drop-title">拖拽文件到这里，或点击选择</p>
        <p id="drop-hint" class="drop-hint">支持 PDF、Word、TXT、Markdown，可多选</p>
      </div>
      <p id="file-error" class="field-error" role="alert" hidden></p>
    </section>

    <section class="panel" aria-labelledby="params-title">
      <h2 id="params-title">2 · 切分参数</h2>
      <div class="params">
        <label for="chunk-mode">切分方式
          <select id="chunk-mode">
            <option value="fixed">固定长度</option>
            <option value="line">按换行</option>
            <option value="paragraph">按段落</option>
          </select>
        </label>
        <label for="chunk-size">Chunk Size
          <input id="chunk-size" type="number" min="1" step="1" value="800" inputmode="numeric">
        </label>
        <label for="chunk-overlap">Chunk Overlap
          <input id="chunk-overlap" type="number" min="0" step="1" value="100" inputmode="numeric">
        </label>
      </div>
      <p id="param-error" class="field-error" role="alert" hidden></p>
      <p class="param-hint">分隔符模式先按行/段切开，再合并到 Chunk Size 以内；Overlap 按完整行/段回带。</p>
    </section>

    <section class="panel" aria-labelledby="queue-title">
      <div class="queue-head">
        <h2 id="queue-title">3 · 待入库文件</h2>
        <button id="clear" class="ghost" type="button" hidden>清空</button>
      </div>
      <p id="queue-empty" class="empty">还没有选择文件</p>
      <ul id="queue" class="queue" aria-live="polite"></ul>
    </section>

    <section class="panel" aria-labelledby="preview-title">
      <div class="queue-head">
        <h2 id="preview-title">4 · 预览</h2>
        <button id="resplit" class="ghost" type="button" hidden>重新切分</button>
      </div>
      <p id="preview-empty" class="empty">还没有选择文件</p>
      <div id="preview" class="preview" hidden>
        <div class="preview-head">
          <span id="preview-name" class="file-name"></span>
          <span id="preview-stats" class="file-size"></span>
          <span id="preview-mode" class="badge"></span>
        </div>
        <p id="preview-status" class="param-hint" role="status" hidden></p>
        <p id="preview-error" class="field-error" role="alert" hidden></p>
        <div id="preview-body" class="preview-body">
          <div class="preview-col">
            <h3>解析原文</h3>
            <pre id="preview-text" class="preview-text"></pre>
            <p id="preview-note" class="param-hint" hidden></p>
          </div>
          <div class="preview-col">
            <h3>切分结果</h3>
            <ol id="chunk-list" class="chunk-list"></ol>
            <p id="chunk-note" class="param-hint" hidden></p>
          </div>
        </div>
      </div>
    </section>

    <section class="panel run" aria-labelledby="run-title">
      <h2 id="run-title" class="sr-only">执行入库</h2>
      <button id="run" class="primary" type="button" disabled>开始入库</button>
      <dl id="summary" class="summary" hidden>
        <div><dt>文档</dt><dd id="stat-files">0</dd></div>
        <div><dt>块数</dt><dd id="stat-chunks">0</dd></div>
        <div><dt>向量维度</dt><dd>512</dd></div>
        <div><dt>集合</dt><dd>knowledge</dd></div>
      </dl>
      <p id="summary-note" class="param-hint" hidden></p>
    </section>
  </div>
  <script src="{{ url_for('static', path='/knowledge.js') }}" defer></script>
</body>
</html>
```

- [ ] **Step 2: 追加样式**

在 `app/static/knowledge.css` 中：

把 `.params input` 选择器改成：

```css
.params input,
.params select {
```

并在 `.params input:focus-visible` 后补上：

```css
.params select:focus-visible {
  outline: 2px solid var(--focus);
  outline-offset: 1px;
}
```

在 `.queue-item` 规则后追加：

```css
.queue-item[data-selected="true"] {
  border-color: var(--focus);
  background: var(--surface);
}

.queue-select {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0;
  border: none;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.queue-select:disabled {
  cursor: default;
}

.queue-select:focus-visible {
  outline: 2px solid var(--focus);
  outline-offset: 3px;
  border-radius: 6px;
}

.file-status[data-state="error"] {
  color: var(--error);
}
```

在 `.summary dd` 后追加预览样式：

```css
.preview {
  margin-top: 4px;
}

.preview-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}

.preview-body {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}

.preview-col {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.preview-col h3 {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--muted);
}

.preview-text {
  margin: 0;
  max-height: 420px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 12px;
  font: inherit;
  font-size: 13px;
}

.chunk-list {
  list-style: none;
  margin: 0;
  padding: 0;
  max-height: 420px;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.chunk-item {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 8px 10px;
}

.chunk-head {
  display: block;
  margin-bottom: 4px;
  font-size: 12px;
  color: var(--muted);
}

.chunk-text {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 13px;
}
```

在文件末尾的 `@media (max-width: 560px)` 之前加：

```css
@media (max-width: 720px) {
  .preview-body {
    grid-template-columns: 1fr;
  }

  .preview-text,
  .chunk-list {
    max-height: 260px;
  }
}
```

- [ ] **Step 3: 检查模板可渲染**

Run:

```bash
uv run python -c "from fastapi.testclient import TestClient; from app.main import app; print(TestClient(app).get('/knowledge').status_code)"
```

Expected: 输出 `200`。

- [ ] **Step 4: 提交**

```bash
git add app/templates/knowledge.html app/static/knowledge.css
git commit -m "Add knowledge preview layout"
```

---

### Task 5: 前端上传、切分与预览交互

**Files:**
- Modify: `app/static/knowledge.js`（整体替换）
- Modify: `tests/knowledge.test.js`

- [ ] **Step 1: 改测试为失败状态**

把 `tests/knowledge.test.js` 整体替换为：

```javascript
const test = require("node:test");
const assert = require("node:assert");
const {
  SUPPORTED_SUFFIXES,
  EMBED_DIM,
  MODE_LABELS,
  isSupportedFile,
  isChunkMode,
  validateChunkParams,
  buildSplitBody,
  formatBytes,
} = require("../app/static/knowledge.js");

test("支持 pdf/docx/txt/markdown，后缀大小写不敏感", () => {
  for (const suffix of SUPPORTED_SUFFIXES) {
    assert.strictEqual(isSupportedFile(`报告${suffix}`), true);
    assert.strictEqual(isSupportedFile(`报告${suffix.toUpperCase()}`), true);
  }
  assert.strictEqual(isSupportedFile("data.csv"), false);
  assert.strictEqual(isSupportedFile("noext"), false);
});

test("embedding 维度与后端 bge-small-zh 一致", () => {
  assert.strictEqual(EMBED_DIM, 512);
});

test("三种切分方式都有中文标签", () => {
  assert.deepStrictEqual(Object.keys(MODE_LABELS).sort(), [
    "fixed",
    "line",
    "paragraph",
  ]);
  assert.strictEqual(isChunkMode("line"), true);
  assert.strictEqual(isChunkMode("sentence"), false);
});

test("切分参数校验", () => {
  assert.strictEqual(validateChunkParams(800, 100), null);
  assert.match(validateChunkParams(0, 0), /Chunk Size/);
  assert.match(validateChunkParams(Number.NaN, 0), /Chunk Size/);
  assert.match(validateChunkParams(800, -1), /Chunk Overlap/);
  assert.match(validateChunkParams(800, 800), /小于/);
});

test("切分请求体只带后端需要的字段", () => {
  const body = buildSplitBody("正文", { mode: "paragraph", size: 800, overlap: 100 });

  assert.deepStrictEqual(body, {
    text: "正文",
    mode: "paragraph",
    size: 800,
    overlap: 100,
  });
});

test("文件大小格式化", () => {
  assert.strictEqual(formatBytes(500), "500 B");
  assert.strictEqual(formatBytes(1024), "1.0 KB");
  assert.strictEqual(formatBytes(10 * 1024 * 1024), "10 MB");
});
```

- [ ] **Step 2: 运行测试确认失败**

Run: `node --test tests/knowledge.test.js`

Expected: 报 `MODE_LABELS` / `isChunkMode` / `buildSplitBody` 未定义，相关测试失败。

- [ ] **Step 3: 替换前端脚本**

把 `app/static/knowledge.js` 整体替换为：

```javascript
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(root);
  } else {
    root.KnowledgeDemo = factory(root);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  const SUPPORTED_SUFFIXES = [".pdf", ".docx", ".txt", ".md", ".markdown"];
  const EMBED_DIM = 512;
  const STEP_MS = 450;
  const DEBOUNCE_MS = 400;
  const TEXT_DISPLAY_LIMIT = 100000;
  const CHUNK_DISPLAY_LIMIT = 200;
  const MODE_LABELS = {
    fixed: "固定长度",
    line: "按换行",
    paragraph: "按段落",
  };

  function suffixOf(name) {
    const index = String(name).lastIndexOf(".");
    return index === -1 ? "" : String(name).slice(index).toLowerCase();
  }

  function isSupportedFile(name) {
    return SUPPORTED_SUFFIXES.includes(suffixOf(name));
  }

  function isChunkMode(mode) {
    return Object.hasOwn(MODE_LABELS, mode);
  }

  function validateChunkParams(size, overlap) {
    if (!Number.isInteger(size) || size <= 0) {
      return "Chunk Size 必须是大于 0 的整数";
    }
    if (!Number.isInteger(overlap) || overlap < 0) {
      return "Chunk Overlap 必须是不小于 0 的整数";
    }
    if (overlap >= size) {
      return "Chunk Overlap 必须小于 Chunk Size";
    }
    return null;
  }

  function buildSplitBody(text, params) {
    return {
      text,
      mode: params.mode,
      size: params.size,
      overlap: params.overlap,
    };
  }

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    const units = ["KB", "MB", "GB"];
    let value = bytes;
    let unit = "B";
    for (const next of units) {
      if (value < 1024) break;
      value /= 1024;
      unit = next;
    }
    return `${value.toFixed(value < 10 ? 1 : 0)} ${unit}`;
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  async function readError(response) {
    try {
      const data = await response.json();
      if (Array.isArray(data.detail)) {
        return data.detail.map((item) => item.msg || String(item)).join("；");
      }
      return data.detail || `请求失败（${response.status}）`;
    } catch {
      return `请求失败（${response.status}）`;
    }
  }

  function initPage(doc = root.document) {
    if (!doc) return;

    const dropzone = doc.getElementById("dropzone");
    const input = doc.getElementById("file-input");
    const fileError = doc.getElementById("file-error");
    const modeInput = doc.getElementById("chunk-mode");
    const sizeInput = doc.getElementById("chunk-size");
    const overlapInput = doc.getElementById("chunk-overlap");
    const paramError = doc.getElementById("param-error");
    const queue = doc.getElementById("queue");
    const queueEmpty = doc.getElementById("queue-empty");
    const clearButton = doc.getElementById("clear");
    const previewPanel = doc.getElementById("preview");
    const previewEmpty = doc.getElementById("preview-empty");
    const previewName = doc.getElementById("preview-name");
    const previewStats = doc.getElementById("preview-stats");
    const previewMode = doc.getElementById("preview-mode");
    const previewStatus = doc.getElementById("preview-status");
    const previewError = doc.getElementById("preview-error");
    const previewBody = doc.getElementById("preview-body");
    const previewText = doc.getElementById("preview-text");
    const previewNote = doc.getElementById("preview-note");
    const chunkList = doc.getElementById("chunk-list");
    const chunkNote = doc.getElementById("chunk-note");
    const resplitButton = doc.getElementById("resplit");
    const runButton = doc.getElementById("run");
    const summary = doc.getElementById("summary");
    const summaryNote = doc.getElementById("summary-note");
    const statFiles = doc.getElementById("stat-files");
    const statChunks = doc.getElementById("stat-chunks");

    if (!dropzone || !input || !queue || !runButton || !modeInput) return;

    const state = {
      items: [],
      selectedId: null,
      running: false,
      uploading: 0,
      token: 0,
    };
    let nextId = 1;
    let debounceId = null;

    function showError(element, message) {
      element.textContent = message || "";
      element.hidden = !message;
    }

    function isReady(item) {
      return item.status === "已解析" || item.status === "已入库";
    }

    function selectedItem() {
      return state.items.find((item) => item.id === state.selectedId) || null;
    }

    function readParams() {
      return {
        mode: modeInput.value,
        size: Number.parseInt(sizeInput.value, 10),
        overlap: Number.parseInt(overlapInput.value, 10),
      };
    }

    function currentParamError() {
      const { mode, size, overlap } = readParams();
      if (!isChunkMode(mode)) return "请选择切分方式";
      return validateChunkParams(size, overlap);
    }

    function refreshControls() {
      const error = currentParamError();
      showError(paramError, error);
      const hasReady = state.items.some(isReady);
      const item = selectedItem();
      runButton.disabled =
        state.running || state.uploading > 0 || !hasReady || Boolean(error);
      clearButton.hidden = state.items.length === 0 || state.running;
      dropzone.classList.toggle(
        "is-disabled",
        state.running || state.uploading > 0
      );
      dropzone.setAttribute(
        "aria-disabled",
        state.running || state.uploading > 0 ? "true" : "false"
      );
      input.disabled = state.running || state.uploading > 0;
      sizeInput.disabled = state.running;
      overlapInput.disabled = state.running;
      modeInput.disabled = state.running;
      resplitButton.hidden = !item || !isReady(item);
      resplitButton.disabled = state.running || Boolean(error);
    }

    function showPreviewEmpty(message) {
      state.token += 1;
      previewPanel.hidden = true;
      previewEmpty.hidden = false;
      previewEmpty.textContent = message;
    }

    function showPreviewLoading(item) {
      previewPanel.hidden = false;
      previewEmpty.hidden = true;
      previewName.textContent = item.name;
      previewStats.textContent = `${item.chars} 字符 · 切分中…`;
      previewMode.textContent = MODE_LABELS[readParams().mode] || "";
      previewStatus.hidden = false;
      previewStatus.textContent = "正在切分…";
      previewError.hidden = true;
    }

    function resetPreview(item) {
      state.token += 1;
      if (!item) {
        showPreviewEmpty(
          state.items.length ? "选择一个文件查看预览" : "还没有选择文件"
        );
        return;
      }
      if (item.status === "解析中") {
        showPreviewEmpty(`正在解析 ${item.name}…`);
        return;
      }
      if (item.status === "解析失败" || item.status === "切分失败") {
        const label = item.status === "切分失败" ? "切分失败" : "解析失败";
        showPreviewEmpty(`${label}：${item.error || "未知错误"}`);
        return;
      }
      showPreviewLoading(item);
      scheduleSplit(item.id, 0);
    }

    function renderQueue() {
      queue.replaceChildren();
      queueEmpty.hidden = state.items.length !== 0;

      for (const item of state.items) {
        const entry = doc.createElement("li");
        entry.className = "queue-item";
        entry.dataset.selected = item.id === state.selectedId ? "true" : "false";

        const row = doc.createElement("div");
        row.className = "file-row";

        const select = doc.createElement("button");
        select.type = "button";
        select.className = "queue-select";
        select.disabled = state.running;
        select.setAttribute(
          "aria-pressed",
          item.id === state.selectedId ? "true" : "false"
        );
        select.setAttribute("aria-label", `预览 ${item.name}`);
        select.addEventListener("click", () => selectItem(item.id));

        const meta = doc.createElement("span");
        meta.className = "file-meta";
        const name = doc.createElement("span");
        name.className = "file-name";
        name.textContent = item.name;
        const size = doc.createElement("span");
        size.className = "file-size";
        size.textContent =
          item.chars == null
            ? formatBytes(item.size)
            : `${formatBytes(item.size)} · ${item.chars} 字符`;
        meta.append(name, size);

        const status = doc.createElement("span");
        status.className = "file-status";
        status.textContent = item.status;
        status.dataset.state = isReady(item)
          ? "done"
          : item.status === "解析失败" || item.status === "切分失败"
            ? "error"
            : "pending";
        status.title = item.error || "";

        const chunks = doc.createElement("span");
        chunks.className = "file-chunks";
        chunks.textContent =
          item.chunkCount == null ? "" : `${item.chunkCount} 块`;

        select.append(meta, status, chunks);

        const remove = doc.createElement("button");
        remove.type = "button";
        remove.className = "remove";
        remove.textContent = "×";
        remove.setAttribute("aria-label", `移除 ${item.name}`);
        remove.disabled = state.running;
        remove.addEventListener("click", () => removeItem(item.id));

        row.append(select, remove);

        const progress = doc.createElement("div");
        progress.className = "file-progress";
        progress.setAttribute("role", "progressbar");
        progress.setAttribute("aria-valuemin", "0");
        progress.setAttribute("aria-valuemax", "100");
        progress.setAttribute("aria-valuenow", String(item.progress));
        const bar = doc.createElement("span");
        bar.className = "bar";
        bar.style.width = `${item.progress}%`;
        progress.append(bar);

        entry.append(row, progress);
        queue.append(entry);
      }
    }

    function renderPreview(item, data) {
      previewPanel.hidden = false;
      previewEmpty.hidden = true;
      previewName.textContent = item.name;
      previewStats.textContent = `${data.char_count} 字符 · ${data.chunk_count} 块`;
      previewMode.textContent = MODE_LABELS[data.mode];
      previewStatus.hidden = true;
      previewError.hidden = true;
      previewBody.hidden = false;

      previewText.textContent = item.text.slice(0, TEXT_DISPLAY_LIMIT);
      previewNote.hidden = item.text.length <= TEXT_DISPLAY_LIMIT;
      previewNote.textContent = `仅展示前 ${TEXT_DISPLAY_LIMIT.toLocaleString()} 字符，完整文本仍参与切分。`;

      chunkList.replaceChildren();
      chunkNote.hidden = true;

      if (data.chunks.length === 0) {
        const empty = doc.createElement("li");
        empty.className = "empty";
        empty.textContent = "没有可切分的文本";
        chunkList.append(empty);
        return;
      }

      for (const chunk of data.chunks.slice(0, CHUNK_DISPLAY_LIMIT)) {
        const entry = doc.createElement("li");
        entry.className = "chunk-item";
        const head = doc.createElement("span");
        head.className = "chunk-head";
        head.textContent = `#${chunk.index + 1} · ${chunk.chars} 字`;
        const text = doc.createElement("p");
        text.className = "chunk-text";
        text.textContent = chunk.text;
        entry.append(head, text);
        chunkList.append(entry);
      }

      if (data.chunk_count > CHUNK_DISPLAY_LIMIT) {
        chunkNote.hidden = false;
        chunkNote.textContent = `仅展示前 ${CHUNK_DISPLAY_LIMIT} 块，共 ${data.chunk_count} 块。`;
      }
    }

    async function requestSplit(text, params) {
      const response = await fetch("/api/knowledge/split", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildSplitBody(text, params)),
      });
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    async function runSplit() {
      const item = selectedItem();
      if (!item || !isReady(item) || state.running) return;
      const params = readParams();
      if (currentParamError()) return;

      const token = ++state.token;
      showPreviewLoading(item);

      try {
        const data = await requestSplit(item.text, params);
        if (token !== state.token) return;
        item.chunkCount = data.chunk_count;
        renderPreview(item, data);
        renderQueue();
      } catch (err) {
        if (token !== state.token) return;
        previewStatus.hidden = true;
        previewBody.hidden = true;
        previewError.hidden = false;
        previewError.textContent = err.message;
      }
    }

    function scheduleSplit(itemId, delay = DEBOUNCE_MS) {
      const item = state.items.find((entry) => entry.id === itemId);
      if (!item || !isReady(item)) return;
      if (debounceId != null) clearTimeout(debounceId);
      debounceId = setTimeout(() => {
        debounceId = null;
        runSplit();
      }, delay);
    }

    async function uploadItem(item, file) {
      state.uploading += 1;
      refreshControls();
      try {
        const form = new FormData();
        form.append("file", file, file.name);
        const response = await fetch("/api/knowledge/upload", {
          method: "POST",
          body: form,
        });
        if (!response.ok) throw new Error(await readError(response));
        const data = await response.json();
        item.text = data.text;
        item.chars = data.chars;
        item.status = "已解析";
        if (!state.selectedId) state.selectedId = item.id;
      } catch (err) {
        item.status = "解析失败";
        item.error = err.message;
      } finally {
        state.uploading -= 1;
        renderQueue();
        refreshControls();
        if (state.selectedId === item.id) resetPreview(item);
      }
    }

    async function addFiles(fileList) {
      if (state.running || !fileList) return;
      const rejected = [];
      const accepted = [];
      for (const file of fileList) {
        if (isSupportedFile(file.name)) accepted.push(file);
        else rejected.push(file.name);
      }
      showError(
        fileError,
        rejected.length ? `已忽略不支持的文件：${rejected.join("、")}` : ""
      );

      for (const file of accepted) {
        const item = {
          id: String(nextId++),
          name: file.name,
          size: file.size,
          text: "",
          chars: null,
          status: "解析中",
          error: null,
          chunkCount: null,
          progress: 0,
        };
        state.items.push(item);
        renderQueue();
        refreshControls();
        await uploadItem(item, file);
      }
    }

    function selectItem(id) {
      if (state.running) return;
      state.selectedId = id;
      renderQueue();
      refreshControls();
      resetPreview(selectedItem());
    }

    function removeItem(id) {
      if (state.running) return;
      state.items = state.items.filter((item) => item.id !== id);
      if (state.selectedId === id) {
        const next =
          state.items.find(isReady) || state.items[0] || null;
        state.selectedId = next ? next.id : null;
      }
      state.token += 1;
      renderQueue();
      refreshControls();
      resetPreview(selectedItem());
    }

    function onParamsChanged() {
      state.token += 1;
      refreshControls();
      const item = selectedItem();
      if (!item || !isReady(item) || currentParamError()) return;
      previewStats.textContent = `${item.chars} 字符 · 切分中…`;
      scheduleSplit(item.id);
    }

    async function run() {
      const error = currentParamError();
      if (error || state.running) {
        showError(paramError, error);
        return;
      }
      const ready = state.items.filter(isReady);
      if (ready.length === 0) return;

      state.running = true;
      summary.hidden = true;
      summaryNote.hidden = true;
      refreshControls();
      renderQueue();

      const params = readParams();
      const runnable = [];
      let skipped = state.items.length - ready.length;

      for (const item of ready) {
        try {
          const data = await requestSplit(item.text, params);
          if (data.chunk_count === 0) {
            skipped += 1;
            continue;
          }
          item.chunkCount = data.chunk_count;
          runnable.push(item);
        } catch (err) {
          item.status = "切分失败";
          item.error = err.message;
          skipped += 1;
        }
      }

      for (const item of runnable) {
        const steps = [
          { status: "解析中", progress: 20 },
          { status: "切分中", progress: 45 },
          { status: "向量化中", progress: 75 },
          { status: "入库中", progress: 92 },
        ];
        for (const step of steps) {
          item.status = step.status;
          item.progress = step.progress;
          renderQueue();
          await sleep(STEP_MS);
        }
        item.status = "已入库";
        item.progress = 100;
        renderQueue();
      }

      const totalChunks = runnable.reduce(
        (sum, item) => sum + (item.chunkCount || 0),
        0
      );
      statFiles.textContent = String(runnable.length);
      statChunks.textContent = String(totalChunks);
      summaryNote.hidden = skipped === 0;
      summaryNote.textContent = skipped
        ? `已跳过 ${skipped} 个文件（解析失败或没有可切分文本）。`
        : "";
      summary.hidden = false;
      state.running = false;
      refreshControls();
      renderQueue();
    }

    dropzone.addEventListener("click", () => {
      if (!state.running) input.click();
    });
    dropzone.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        if (!state.running) input.click();
      }
    });
    dropzone.addEventListener("dragover", (event) => {
      event.preventDefault();
      if (!state.running) dropzone.classList.add("is-dragover");
    });
    dropzone.addEventListener("dragleave", () => {
      dropzone.classList.remove("is-dragover");
    });
    dropzone.addEventListener("drop", (event) => {
      event.preventDefault();
      dropzone.classList.remove("is-dragover");
      addFiles(event.dataTransfer?.files);
    });
    input.addEventListener("change", () => {
      addFiles(input.files);
      input.value = "";
    });
    sizeInput.addEventListener("input", onParamsChanged);
    overlapInput.addEventListener("input", onParamsChanged);
    modeInput.addEventListener("change", onParamsChanged);
    resplitButton.addEventListener("click", runSplit);
    runButton.addEventListener("click", run);
    clearButton.addEventListener("click", () => {
      state.items = [];
      state.selectedId = null;
      state.token += 1;
      summary.hidden = true;
      summaryNote.hidden = true;
      renderQueue();
      refreshControls();
      resetPreview(null);
    });

    refreshControls();
    renderQueue();
    resetPreview(null);
  }

  const api = {
    SUPPORTED_SUFFIXES,
    EMBED_DIM,
    MODE_LABELS,
    isSupportedFile,
    isChunkMode,
    validateChunkParams,
    buildSplitBody,
    formatBytes,
    initPage,
  };

  if (typeof root.document !== "undefined") {
    if (root.document.readyState === "loading") {
      root.document.addEventListener("DOMContentLoaded", () => initPage());
    } else {
      initPage();
    }
  }

  return api;
});
```

- [ ] **Step 4: 运行前端测试**

Run: `node --test tests/knowledge.test.js`

Expected: 6 个测试全部 PASS。

- [ ] **Step 5: 跑全量前端测试**

Run: `node --test tests/*.test.js`

Expected: 全部 PASS。

- [ ] **Step 6: 提交**

```bash
git add app/static/knowledge.js tests/knowledge.test.js
git commit -m "Wire knowledge preview to backend splitting"
```

---

### Task 6: 文档与端到端验收

**Files:**
- Modify: `docs/rag-environment.md`

- [ ] **Step 1: 更新 RAG 文档**

在 `docs/rag-environment.md` 的“环节”表格中，把文本切分行改为：

```markdown
| 文本切分 Chunk Size / Overlap | 可用：固定长度 / 按换行 / 按段落，`app/rag/chunker.py` |
```

在“模块”代码块中把 chunker 行改为：

```
  chunker.py     split_text(text, size, overlap, mode)   fixed / line / paragraph
```

在“注意事项”中，把“切分按字符窗口，不保证句子边界；需要更精细切分时替换 `split_text()` 的实现即可。”替换为：

```markdown
- 切分支持三种模式：`fixed` 字符窗口；`line` 按 `\n` 拆行；`paragraph` 按空行拆段。后两者先把相邻行/段合并到 Chunk Size 以内，单个行/段超长时再按字符窗口切分。
- 分隔符模式的 Overlap 按完整行/段回带，不把行/段切半；能装进预算的尾部单元才会重复。
```

在“## 下一步”之前插入：

```markdown
## 知识库预览接口

知识库页的上传解析与切分已接真实后端；向量化与写入 Qdrant 仍为模拟。

| 接口 | 说明 |
| --- | --- |
| `POST /api/knowledge/upload` | multipart 上传，返回 `{name, chars, text}`；上限 10MB，支持 txt/md/pdf/docx |
| `POST /api/knowledge/split` | `{text, mode, size, overlap}`，返回块列表 `{index, chars, text}`；单次最多 10000 块 |

```

- [ ] **Step 2: 跑后端全量测试**

Run: `uv run --with pytest python -m pytest -q`

Expected: 全部 PASS。若有与本任务无关的既有失败，记录失败用例名并在最终汇报中说明，不要修改无关代码。

- [ ] **Step 3: 启动开发服务做端到端验收**

Run:

```bash
uv run uvicorn app.main:app --port 8011
```

另开一个终端准备样例文件：

```bash
mkdir -p /tmp/kb-preview
printf '第一段第一行\n第一段第二行\n\n第二段\n\n第三段' > /tmp/kb-preview/note.txt
```

在浏览器打开 `http://127.0.0.1:8011/knowledge`，执行并记录：

1. 上传 `/tmp/kb-preview/note.txt`：队列出现 `已解析`，显示 `23 字符`；预览默认选中该文件。
2. 切分方式选“按换行”，Size=10、Overlap=0：预览块数应为 3，且块内不出现空行。
3. 切分方式选“按段落”：预览块数应为 3，第一段的 `第一段第一行\n第一段第二行` 保持在同一块或被定长切开，但不会按单换行拆成独立块。
4. 切分方式选“固定长度”：块数与预览随 Size 变化（把 Size 改成 5，块数应增加）。
5. 快速把 Size 从 800 改到 5 再改回 800：最终预览块数与 Size=800 时一致，不出现旧结果覆盖。
6. 上传一个 `.csv`：只出现“已忽略不支持的文件”，队列不新增。
7. 上传 `/tmp/kb-preview/note.txt` 后点“开始入库”：汇总块数与当前预览一致，动画依次经过解析/切分/向量化/入库。
8. 再上传一个文件，在它仍显示“解析中”时观察：`#clear` 不可见；此时点该行的 `×` 移除，不出现指向已删除文件的预览，选中状态与队列一致；用键盘聚焦某行的预览按钮后移除该行，焦点应落到下一行的预览按钮（`document.activeElement.className` 为 `queue-select`）。
9. 准备空白文件 `printf '   \n  ' > /tmp/kb-preview/blank.txt` 并上传，点“开始入库”：汇总显示“已跳过 1 个文件（没有可切分文本 1 个）”，该文件仍保持“已解析”而不是失败。
10. 准备超长文件 `python3 -c "print('a' * 10001)" > /tmp/kb-preview/big.txt` 并上传，把 Size 设为 1、Overlap 设为 0：预览区出现“切分块数超过 10000 上限”的错误；点“开始入库”后汇总说明包含 `切分失败 1 个：big.txt`，该文件仍为“已解析”；把 Size 改回 800 后可重新成功入库。

若浏览器工具因隐藏标签页无法截图，用 `evaluate_script` 读取 `#preview-stats`、`#chunk-list`、`#summary-note` 的文本与子项数量作为数字证据，并把视觉观感留给用户确认。

- [ ] **Step 4: 停止开发服务并清理样例**

停止 `uvicorn` 进程，删除 `/tmp/kb-preview`。

- [ ] **Step 5: 提交文档**

```bash
git add docs/rag-environment.md
git commit -m "Document knowledge preview endpoints"
```

---

## 执行期修订（2026-12-05）

Task 3 代码评审发现切分接口在 `size` 无上限时可被小请求放大成大量内存分配，已在合并前修复：

- `split_text` 新增可选 `max_chunks`，边生成边检查；`_split_fixed` 用 `_fixed_chunk_count` 预判块数，超限时直接报错、不分配列表。
- `SplitRequest.size` 加上限 `le=8000`（`MAX_CHUNK_SIZE`）；`text` 上限 `MAX_SPLIT_TEXT = 10 MiB` 字符，由字段校验器给出中文 422（不再用 `max_length` 的英文报错）。上传解析后按同一上限复查，超限返回 413，避免文件上传成功却永远无法切分。
- 上传解析失败返回固定文案 `解析失败：文件内容无法解析`，详细异常只写服务端日志，避免泄露临时文件路径。
- 限额提示由常量推导，不再硬编码 `10MB` / `10000`。

对后续任务的影响：Task 4 的 Chunk Size 输入需加 `max="8000"`；Task 5 的 `validateChunkParams` 需拒绝 `size > 8000`，并补一条对应测试。

Task 5 代码评审后的修订：

- 上传期间隐藏“清空”，并在上传 `await` 返回后校验条目仍在队列中，避免清空/移除造成幽灵预览。
- 切分中的预览隐藏正文区，不再在新文件名下展示上一个文件的旧文本与旧块。
- `开始入库` 先取消待触发的防抖、递增请求序号；入库结束（含异常）统一复位状态并刷新预览。
- 入库时切分失败不再把条目改成不可重试的“切分失败”，而是在汇总说明中按原因列出文件名与错误；条目保持“已解析”可重试。
- 队列改为按 `data-id` 原地更新，去掉 `aria-live` 列表播报，改用隐藏的 `#queue-status` 只在解析完成/失败、移除、清空、入库结束时播报。
- 附带修复：`formatBytes` 边界（1048575 → `1.0 MB`）与非法值、`readError` 非字符串 detail、拖拽在解析期间被忽略、`run` 用 `try/finally` 复位。
- 暂不处理：切分接口仍返回全部块（上限 10000）而页面只展示 200，增加 `limit` 参数会改动前后端契约；真实成本是每次防抖都重传全文并接收全部块文本，留待真实入库时一并设计。
- 暂不处理：入库开始时“开始入库”按钮被禁用会把键盘焦点丢回 `body`；改焦点策略需把按钮切换为 `aria-disabled` 交互，留待后续可访问性专项处理。
- 此轮修复没有新增 DOM 级自动化测试（仓库尚无浏览器测试环境），对应的并发与失败路径写进了 Task 6 的验收步骤 8–10。

## 自查清单

- [ ] 三种切分模式都有单元测试和接口测试
- [ ] 上传只解析一次，改参数不重传文件
- [ ] 防抖、请求序号、错误状态都已接线
- [ ] 原文与块列表都有渲染上限
- [ ] 入库块数来自真实切分，页面仍标注向量化/写库为模拟
- [ ] 提交只包含本任务文件，未触碰 `app/agents/general/agent.py`
