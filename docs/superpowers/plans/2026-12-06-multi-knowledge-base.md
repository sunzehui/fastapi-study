# 多知识库实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把单一知识库拆成多个 Qdrant 集合，支持列出/新建/删除知识库，并让入库、检索、条目浏览与删除都作用于选中的库。

**Architecture:** 知识库名称即 Qdrant 集合名；store 层所有函数增加 `collection` 参数；HTTP 接口按 `/api/knowledge/bases/{name}/...` 嵌套；页面顶部新增知识库工具条，条目/检索/入库请求都带当前库名，并用 token 丢弃切换库后的过期响应。

**Tech Stack:** FastAPI、Pydantic v2、qdrant-client（嵌入式本地模式）、fastembed、原生 JS（UMD）、node:test、pytest。

**Spec:** `docs/superpowers/specs/2026-12-06-multi-knowledge-base-design.md`

## Global Constraints

- 不创建 git 提交（用户未要求）；每个任务结束只保留工作区改动。
- 知识库名称：`strip` 后 1–32 字符，禁止 `/` 与控制字符；允许中文、空格、点号；重名创建返回 409。
- 现有 `knowledge` 集合不迁移、不特殊处理，作为普通库出现。
- `upload` / `split` / `embed` 接口路径与职责保持不变。
- store 函数的 `collection=None` 表示 `config.rag_collection`，脚本与旧测试保持兼容。
- API 不再隐式建库：作用域接口先检查集合存在，不存在返回 404 `知识库不存在`。
- 验证命令：
  - Python：`uv run --with pytest python -m pytest -q`
  - 前端：`node --test tests/*.test.js`
  - 语法：`node --check app/static/knowledge.js`
- 浏览器是隐藏标签页：用 `evaluate_script` 驱动点击/表单，`wait_for` 的 `text` 传数组；像素级观感留给用户确认。

---

## File Structure

| 文件 | 职责 |
| --- | --- |
| `app/rag/store.py` | 集合级原语（列表/创建/删除/存在性）+ 所有读写函数的 `collection` 参数 |
| `app/rag/pipeline.py` | `retrieve()` 透传库名 |
| `app/schema/knowledge.py` | 库名校验、`CreateBaseRequest`、`BaseInfo`、`BaseListResult` |
| `app/api/knowledge.py` | `/bases` CRUD 与所有 `/bases/{name}/...` 作用域接口 |
| `app/templates/knowledge.html` | 「0 · 知识库」工具条 |
| `app/static/knowledge.js` | 纯函数、基库状态、作用域请求、toolbar 交互、token 防串 |
| `app/static/knowledge.css` | 工具条样式 |
| `tests/test_rag_env.py` | store 多集合与 pipeline 库名透传 |
| `tests/test_knowledge_schema.py` | 库名校验单测 |
| `tests/test_knowledge_api.py` | bases CRUD、作用域接口、404、库隔离传参 |
| `tests/knowledge.test.js` | 前端纯函数 |
| `docs/rag-environment.md` | 接口表与页面说明 |

---

## Task 1: store 多集合与 `collection` 参数

**Files:**
- Modify: `app/rag/store.py`
- Test: `tests/test_rag_env.py`

**Interfaces:**
- Consumes: `config.rag_collection`、`EMBED_DIM`
- Produces:
  - `list_collections(*, client=None) -> list[str]`
  - `collection_exists(name: str, *, client=None) -> bool`
  - `create_collection(name: str, *, client=None) -> None`（重名抛 `ValueError("知识库已存在")`）
  - `drop_collection(name: str, *, client=None) -> bool`
  - `ensure_collection(client=None, *, collection=None)`
  - `upsert(points, *, collection=None, client=None)`
  - `search(vector, *, limit=None, collection=None, client=None)`
  - `count_points(*, collection=None, client=None) -> int`
  - `list_points(limit=100, *, offset=None, collection=None, client=None)`
  - `delete_points(ids, *, collection=None, client=None) -> int`
  - `clear_points(*, collection=None, client=None) -> int`

- [x] **Step 1: 写失败测试（追加到 `tests/test_rag_env.py` 末尾）**

```python
def test_list_collections_returns_sorted_names(tmp_path):
    client = QdrantClient(path=str(tmp_path / "bases"))
    try:
        create_collection("beta", client=client)
        create_collection("alpha", client=client)
        assert list_collections(client=client) == ["alpha", "beta"]
        assert collection_exists("alpha", client=client) is True
        assert collection_exists("missing", client=client) is False
    finally:
        client.close()


def test_create_collection_rejects_duplicate(tmp_path):
    client = QdrantClient(path=str(tmp_path / "bases-dup"))
    try:
        create_collection("alpha", client=client)
        with pytest.raises(ValueError, match="知识库已存在"):
            create_collection("alpha", client=client)
    finally:
        client.close()


def test_drop_collection_reports_whether_deleted(tmp_path):
    client = QdrantClient(path=str(tmp_path / "bases-drop"))
    try:
        create_collection("alpha", client=client)
        assert drop_collection("alpha", client=client) is True
        assert drop_collection("alpha", client=client) is False
        assert list_collections(client=client) == []
    finally:
        client.close()


def test_points_are_isolated_between_collections(tmp_path):
    client = QdrantClient(path=str(tmp_path / "bases-iso"))
    try:
        create_collection("alpha", client=client)
        create_collection("beta", client=client)
        upsert(
            [PointStruct(id=1, vector=_unit(0), payload={"text": "甲"})],
            collection="alpha",
            client=client,
        )
        upsert(
            [PointStruct(id=1, vector=_unit(0), payload={"text": "乙"})],
            collection="beta",
            client=client,
        )

        assert count_points(collection="alpha", client=client) == 1
        assert count_points(collection="beta", client=client) == 1
        alpha, _ = list_points(10, collection="alpha", client=client)
        beta, _ = list_points(10, collection="beta", client=client)
        assert [point.payload["text"] for point in alpha] == ["甲"]
        assert [point.payload["text"] for point in beta] == ["乙"]
    finally:
        client.close()


def test_scoped_delete_and_clear_only_touch_target_collection(tmp_path):
    client = QdrantClient(path=str(tmp_path / "bases-del"))
    try:
        _seed_list_points(client, 2)
        create_collection("other", client=client)
        upsert(
            [PointStruct(id=0, vector=_unit(0), payload={"text": "保留"})],
            collection="other",
            client=client,
        )

        assert delete_points([0], client=client) == 1
        assert count_points(client=client) == 1
        assert count_points(collection="other", client=client) == 1

        assert clear_points(client=client) == 1
        assert count_points(client=client) == 0
        assert count_points(collection="other", client=client) == 1
    finally:
        client.close()
```

同时把 `tests/test_rag_env.py` 顶部的 store 导入改成：

```python
from app.rag.store import (
    clear_points,
    collection_exists,
    count_points,
    create_collection,
    delete_points,
    drop_collection,
    ensure_collection,
    list_collections,
    list_points,
    search,
    upsert,
)
```

- [x] **Step 2: 运行测试确认失败**

Run: `uv run --with pytest python -m pytest tests/test_rag_env.py -q -k "collections or isolated or scoped_delete"`

Expected: FAIL/ERROR，提示 `ImportError: cannot import name 'list_collections'`。

- [x] **Step 3: 实现 `app/rag/store.py`**

把文件整体替换为：

```python
from functools import lru_cache
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    Filter,
    PointIdsList,
    PointStruct,
    Record,
    ScoredPoint,
    VectorParams,
)

from ..core.config import config
from .embedding import EMBED_DIM


def _name(collection: str | None) -> str:
    return collection or config.rag_collection


@lru_cache(maxsize=1)
def get_client() -> QdrantClient:
    """嵌入式 Qdrant（无服务端），数据落盘到 config.rag_qdrant_path。

    本地模式同一路径同一时间只允许一个进程打开。
    """
    path = Path(config.rag_qdrant_path)
    path.mkdir(parents=True, exist_ok=True)
    return QdrantClient(path=str(path))


def list_collections(*, client: QdrantClient | None = None) -> list[str]:
    client = client or get_client()
    return sorted(item.name for item in client.get_collections().collections)


def collection_exists(name: str, *, client: QdrantClient | None = None) -> bool:
    client = client or get_client()
    return client.collection_exists(name)


def create_collection(name: str, *, client: QdrantClient | None = None) -> None:
    client = client or get_client()
    if client.collection_exists(name):
        raise ValueError("知识库已存在")
    client.create_collection(
        collection_name=name,
        vectors_config=VectorParams(size=EMBED_DIM, distance=Distance.COSINE),
    )


def drop_collection(name: str, *, client: QdrantClient | None = None) -> bool:
    client = client or get_client()
    if not client.collection_exists(name):
        return False
    client.delete_collection(name)
    return True


def ensure_collection(
    client: QdrantClient | None = None,
    *,
    collection: str | None = None,
) -> None:
    client = client or get_client()
    name = _name(collection)
    if not client.collection_exists(name):
        client.create_collection(
            collection_name=name,
            vectors_config=VectorParams(size=EMBED_DIM, distance=Distance.COSINE),
        )


def upsert(
    points: list[PointStruct],
    *,
    collection: str | None = None,
    client: QdrantClient | None = None,
) -> None:
    client = client or get_client()
    ensure_collection(client, collection=collection)
    client.upsert(collection_name=_name(collection), points=points)


def search(
    vector: list[float],
    *,
    limit: int | None = None,
    collection: str | None = None,
    client: QdrantClient | None = None,
) -> list[ScoredPoint]:
    client = client or get_client()
    result = client.query_points(
        collection_name=_name(collection),
        query=vector,
        limit=limit or config.rag_top_k,
        with_payload=True,
    )
    return result.points


def count_points(
    *, collection: str | None = None, client: QdrantClient | None = None
) -> int:
    client = client or get_client()
    return client.count(collection_name=_name(collection), exact=True).count


def list_points(
    limit: int = 100,
    *,
    offset: int | str | None = None,
    collection: str | None = None,
    client: QdrantClient | None = None,
) -> tuple[list[Record], int | str | None]:
    """按 id 游标分页列出知识块（带 payload，不带向量）。"""
    client = client or get_client()
    points, next_offset = client.scroll(
        collection_name=_name(collection),
        limit=limit,
        offset=offset,
        with_payload=True,
        with_vectors=False,
    )
    return points, next_offset


def delete_points(
    ids: list[int | str],
    *,
    collection: str | None = None,
    client: QdrantClient | None = None,
) -> int:
    """删除指定点，返回实际存在的删除数量。"""
    client = client or get_client()
    existing = client.retrieve(
        collection_name=_name(collection),
        ids=ids,
        with_payload=False,
        with_vectors=False,
    )
    if not existing:
        return 0
    client.delete(
        collection_name=_name(collection),
        points_selector=PointIdsList(points=[point.id for point in existing]),
    )
    return len(existing)


def clear_points(
    *, collection: str | None = None, client: QdrantClient | None = None
) -> int:
    """清空集合内所有点（保留集合本身），返回清空前的数量。"""
    client = client or get_client()
    total = client.count(collection_name=_name(collection), exact=True).count
    if total:
        client.delete(
            collection_name=_name(collection),
            points_selector=Filter(),
        )
    return total
```

- [x] **Step 4: 运行测试确认通过**

Run: `uv run --with pytest python -m pytest tests/test_rag_env.py -q`

Expected: PASS（原有测试也全部通过）。

- [x] **Step 5: 检查旧脚本兼容**

Run: `uv run python -c "from app.rag.store import ensure_collection; print(callable(ensure_collection))"`

Expected: 输出 `True`（`ensure_collection(client)` 的位置参数仍可用）。

---

## Task 2: `pipeline.retrieve` 透传库名

**Files:**
- Modify: `app/rag/pipeline.py`
- Test: `tests/test_rag_env.py`

**Interfaces:**
- Consumes: `store.ensure_collection(collection=...)`、`store.search(collection=...)`
- Produces: `retrieve(question: str, *, top_k: int | None = None, collection: str | None = None) -> list[dict]`

- [x] **Step 1: 更新测试辅助函数并新增测试**

把 `tests/test_rag_env.py` 中的 `_patch_retrieve` 替换为：

```python
def _patch_retrieve(monkeypatch, hits: list[ScoredPoint]) -> dict:
    calls: dict = {}

    def fake_embed(question: str) -> list[float]:
        calls["question"] = question
        return [1.0] + [0.0] * (EMBED_DIM - 1)

    def fake_search(
        vector: list[float],
        *,
        limit: int | None = None,
        collection: str | None = None,
    ):
        calls["vector"] = vector
        calls["limit"] = limit
        calls["collection"] = collection
        return hits

    def fake_ensure(**kwargs):
        calls["ensured"] = True
        calls["ensure_collection"] = kwargs.get("collection")

    monkeypatch.setattr(pipeline, "ensure_collection", fake_ensure, raising=False)
    monkeypatch.setattr(pipeline, "embed_query", fake_embed, raising=False)
    monkeypatch.setattr(pipeline, "search", fake_search, raising=False)
    return calls
```

在 `test_retrieve_blank_question_returns_empty_without_model_or_store` 之后追加：

```python
def test_retrieve_forwards_collection(monkeypatch):
    calls = _patch_retrieve(monkeypatch, [])

    assert pipeline.retrieve("问题", collection="产品库") == []
    assert calls["ensure_collection"] == "产品库"
    assert calls["collection"] == "产品库"
```

- [x] **Step 2: 运行测试确认失败**

Run: `uv run --with pytest python -m pytest tests/test_rag_env.py -q -k "retrieve"`

Expected: FAIL，`retrieve() got an unexpected keyword argument 'collection'`。

- [x] **Step 3: 修改 `app/rag/pipeline.py` 的 `retrieve`**

```python
def retrieve(
    question: str,
    *,
    top_k: int | None = None,
    collection: str | None = None,
) -> list[dict]:
    """把问题向量化后检索最相似的知识块。

    空问题直接返回空列表；top_k 缺省时由 store 使用 config.rag_top_k；
    collection 缺省时作用于 config.rag_collection。
    返回 [{"text", "source", "score"}]，payload 缺字段时用空字符串兜底。
    """
    if top_k is not None and top_k <= 0:
        raise ValueError("top_k 必须大于 0")
    if not question.strip():
        return []
    ensure_collection(collection=collection)
    vector = embed_query(question)
    return [
        {
            "text": (hit.payload or {}).get("text", ""),
            "source": (hit.payload or {}).get("source", ""),
            "score": float(hit.score),
        }
        for hit in search(vector, limit=top_k, collection=collection)
    ]
```

- [x] **Step 4: 运行测试确认通过**

Run: `uv run --with pytest python -m pytest tests/test_rag_env.py -q -k "retrieve"`

Expected: PASS。

---

## Task 3: 库名校验与 schema

**Files:**
- Create: `tests/test_knowledge_schema.py`
- Modify: `app/schema/knowledge.py`

**Interfaces:**
- Produces:
  - `MAX_BASE_NAME_LEN = 32`
  - `CreateBaseRequest(name: str)`（自动 `strip` 并校验）
  - `BaseInfo {name: str, count: int}`
  - `BaseListResult {bases: list[BaseInfo]}`

- [x] **Step 1: 写失败测试 `tests/test_knowledge_schema.py`**

```python
import pytest
from pydantic import ValidationError

from app.schema.knowledge import MAX_BASE_NAME_LEN, CreateBaseRequest


def test_create_base_request_strips_name():
    assert CreateBaseRequest(name="  产品文档  ").name == "产品文档"


def test_create_base_request_allows_chinese_space_and_dot():
    assert CreateBaseRequest(name="知识 库.v1").name == "知识 库.v1"


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("   ", "不能为空"),
        ("x" * (MAX_BASE_NAME_LEN + 1), "不能超过"),
        ("a/b", "不能包含 /"),
        ("a\x00b", "控制字符"),
        ("a\x7fb", "控制字符"),
    ],
)
def test_create_base_request_rejects_bad_name(name, message):
    with pytest.raises(ValidationError, match=message):
        CreateBaseRequest(name=name)
```

- [x] **Step 2: 运行测试确认失败**

Run: `uv run --with pytest python -m pytest tests/test_knowledge_schema.py -q`

Expected: ERROR，`cannot import name 'MAX_BASE_NAME_LEN'`。

- [x] **Step 3: 在 `app/schema/knowledge.py` 末尾追加**

```python
MAX_BASE_NAME_LEN = 32


def _clean_base_name(value: str) -> str:
    name = value.strip()
    if not name:
        raise ValueError("知识库名称不能为空")
    if len(name) > MAX_BASE_NAME_LEN:
        raise ValueError(f"知识库名称不能超过 {MAX_BASE_NAME_LEN} 个字符")
    if "/" in name:
        raise ValueError("知识库名称不能包含 /")
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise ValueError("知识库名称不能包含控制字符")
    return name


class CreateBaseRequest(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: str) -> str:
        return _clean_base_name(value)


class BaseInfo(BaseModel):
    name: str
    count: int


class BaseListResult(BaseModel):
    bases: list[BaseInfo]
```

- [x] **Step 4: 运行测试确认通过**

Run: `uv run --with pytest python -m pytest tests/test_knowledge_schema.py -q`

Expected: PASS（7 passed：2 个正向 + 5 个参数化）。

---

## Task 4: `/api/knowledge/bases` CRUD

**Files:**
- Modify: `app/api/knowledge.py`
- Test: `tests/test_knowledge_api.py`

**Interfaces:**
- Consumes: `store.list_collections`、`collection_exists`、`count_points`、`create_collection`、`drop_collection`
- Produces:
  - `GET /api/knowledge/bases` → `BaseListResult`
  - `POST /api/knowledge/bases` → `BaseInfo`（200）
  - `DELETE /api/knowledge/bases/{name}` → `DeleteResult`
  - 内部辅助 `_require_collection(name) -> None`（404 `知识库不存在`）

- [x] **Step 1: 在 `tests/test_knowledge_api.py` 顶部加 fixture 与辅助常量**

把文件顶部改成：

```python
import pytest
from fastapi.testclient import TestClient

from app.api import knowledge
from app.main import app
from app.schema import knowledge as knowledge_schema

client = TestClient(app)

BASE = "kb"


@pytest.fixture(autouse=True)
def _base_exists(monkeypatch):
    monkeypatch.setattr(knowledge, "collection_exists", lambda name: True)
```

- [x] **Step 2: 追加失败测试到 `tests/test_knowledge_api.py` 末尾**

```python
def test_list_bases_includes_counts(monkeypatch):
    monkeypatch.setattr(
        knowledge, "list_collections", lambda: ["knowledge", "产品库"]
    )
    monkeypatch.setattr(
        knowledge,
        "count_points",
        lambda *, collection: {"knowledge": 3, "产品库": 0}[collection],
    )

    response = client.get("/api/knowledge/bases")

    assert response.status_code == 200
    assert response.json() == {
        "bases": [
            {"name": "knowledge", "count": 3},
            {"name": "产品库", "count": 0},
        ]
    }


def test_create_base_returns_empty_base(monkeypatch):
    created = []
    monkeypatch.setattr(knowledge, "create_collection", created.append)

    response = client.post(
        "/api/knowledge/bases", json={"name": "  产品文档  "}
    )

    assert response.status_code == 200
    assert response.json() == {"name": "产品文档", "count": 0}
    assert created == ["产品文档"]


def test_create_base_conflict_returns_409(monkeypatch):
    def fail(_name):
        raise ValueError("知识库已存在")

    monkeypatch.setattr(knowledge, "create_collection", fail)

    response = client.post("/api/knowledge/bases", json={"name": "产品文档"})

    assert response.status_code == 409
    assert response.json()["detail"] == "知识库已存在"


def test_create_base_rejects_bad_name():
    bad_names = ["", "x" * (knowledge_schema.MAX_BASE_NAME_LEN + 1), "a/b"]
    for name in bad_names:
        response = client.post("/api/knowledge/bases", json={"name": name})
        assert response.status_code == 422


def test_delete_base_returns_deleted_count(monkeypatch):
    monkeypatch.setattr(
        knowledge, "count_points", lambda *, collection: 4
    )
    dropped = []
    monkeypatch.setattr(
        knowledge, "drop_collection", lambda name: dropped.append(name) or True
    )

    response = client.delete("/api/knowledge/bases/产品库")

    assert response.status_code == 200
    assert response.json() == {"deleted": 4}
    assert dropped == ["产品库"]


def test_delete_base_missing_returns_404(monkeypatch):
    monkeypatch.setattr(knowledge, "collection_exists", lambda name: False)

    response = client.delete("/api/knowledge/bases/nope")

    assert response.status_code == 404
    assert response.json()["detail"] == "知识库不存在"
```

- [x] **Step 3: 运行测试确认失败**

Run: `uv run --with pytest python -m pytest tests/test_knowledge_api.py -q -k "bases or base"`

Expected: FAIL/ERROR，`AttributeError: module 'app.api.knowledge' has no attribute 'list_collections'` 或 404。

- [x] **Step 4: 修改 `app/api/knowledge.py`**

导入改为：

```python
from ..rag.store import (
    clear_points,
    collection_exists,
    count_points,
    create_collection,
    delete_points,
    drop_collection,
    list_collections,
    list_points,
    upsert,
)
from ..schema.knowledge import (
    DEFAULT_ITEMS_LIMIT,
    MAX_ITEMS_LIMIT,
    MAX_SPLIT_TEXT,
    BaseInfo,
    BaseListResult,
    CreateBaseRequest,
    DeleteResult,
    EmbedTextsRequest,
    EmbedTextsResult,
    IngestRequest,
    IngestResult,
    ItemsResult,
    SearchRequest,
    SearchResult,
    SplitRequest,
    SplitResult,
    UploadResult,
)
```

在 `search` 端点之前插入：

```python
def _require_collection(name: str) -> None:
    if not collection_exists(name):
        raise HTTPException(status_code=404, detail="知识库不存在")


@router.get("/bases", response_model=BaseListResult)
def bases():
    return {
        "bases": [
            {"name": name, "count": count_points(collection=name)}
            for name in list_collections()
        ]
    }


@router.post("/bases", response_model=BaseInfo)
def create_base(body: CreateBaseRequest):
    try:
        create_collection(body.name)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"name": body.name, "count": 0}


@router.delete("/bases/{name}", response_model=DeleteResult)
def delete_base(name: str):
    _require_collection(name)
    deleted = count_points(collection=name)
    drop_collection(name)
    return {"deleted": deleted}
```

- [x] **Step 5: 运行测试确认通过**

Run: `uv run --with pytest python -m pytest tests/test_knowledge_api.py -q`

Expected: PASS（此时旧作用域接口仍在，旧测试仍绿）。

---

## Task 5: 作用域接口迁到 `/bases/{name}/...`

**Files:**
- Modify: `app/api/knowledge.py`
- Test: `tests/test_knowledge_api.py`

**Interfaces:**
- Consumes: `_require_collection`、`upsert(collection=...)`、`retrieve(..., collection=...)`、`list_points/count_points/delete_points/clear_points(collection=...)`
- Produces:
  - `POST /bases/{name}/ingest`
  - `POST /bases/{name}/search`
  - `GET /bases/{name}/items`
  - `DELETE /bases/{name}/items`
  - `DELETE /bases/{name}/items/{item_id}`
  - 删除旧路径 `/ingest`、`/search`、`/items*`

- [x] **Step 1: 改 `app/api/knowledge.py` 的作用域端点**

删除顶部 `from ..core.config import config`（迁到按库后不再使用，留着会被 ruff 报 F401）。

删除现有 `/ingest`、`/search`、`/items`、`DELETE /items`、`DELETE /items/{item_id}`，替换为：

```python
@router.post("/bases/{name}/ingest", response_model=IngestResult)
def ingest(name: str, body: IngestRequest):
    _require_collection(name)
    points = [
        PointStruct(
            id=str(uuid5(NAMESPACE_URL, f"{body.source}#{point.id}")),
            vector=point.vector,
            payload={
                "source": body.source,
                "text": point.payload["text"],
                "index": point.id,
            },
        )
        for point in body.points
    ]
    if points:
        upsert(points, collection=name)
    return {"written": len(points), "collection": name}


@router.post("/bases/{name}/search", response_model=SearchResult)
def search(name: str, body: SearchRequest):
    _require_collection(name)
    try:
        hits = retrieve(body.question, top_k=body.top_k, collection=name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"count": len(hits), "hits": hits}


def _parse_offset(value: str | None) -> int | str | None:
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        return value


@router.get("/bases/{name}/items", response_model=ItemsResult)
def items(
    name: str,
    limit: int = Query(DEFAULT_ITEMS_LIMIT, ge=1, le=MAX_ITEMS_LIMIT),
    offset: str | None = None,
):
    _require_collection(name)
    points, next_offset = list_points(
        limit, offset=_parse_offset(offset), collection=name
    )
    total = count_points(collection=name)
    return {
        "total": total,
        "count": len(points),
        "next_offset": None if next_offset is None else str(next_offset),
        "items": [
            {
                "id": str(point.id),
                "source": (point.payload or {}).get("source", ""),
                "index": (point.payload or {}).get("index"),
                "text": (point.payload or {}).get("text", ""),
            }
            for point in points
        ],
    }


@router.delete("/bases/{name}/items", response_model=DeleteResult)
def clear_items(name: str):
    _require_collection(name)
    return {"deleted": clear_points(collection=name)}


@router.delete("/bases/{name}/items/{item_id}", response_model=DeleteResult)
def delete_item(name: str, item_id: str):
    _require_collection(name)
    try:
        normalized = str(UUID(item_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="知识条目不存在") from None

    deleted = delete_points([normalized], collection=name)
    if not deleted:
        raise HTTPException(status_code=404, detail="知识条目不存在")
    return {"deleted": deleted}
```

- [x] **Step 2: 更新现有测试的 URL 与 fake 签名**

在 `tests/test_knowledge_api.py` 中做以下替换（保持测试数量不变）：

| 旧 URL | 新 URL |
| --- | --- |
| `"/api/knowledge/ingest"` | `f"/api/knowledge/bases/{BASE}/ingest"` |
| `"/api/knowledge/search"` | `f"/api/knowledge/bases/{BASE}/search"` |
| `"/api/knowledge/items"` | `f"/api/knowledge/bases/{BASE}/items"` |
| `f"/api/knowledge/items/{ITEM_ID}"` | `f"/api/knowledge/bases/{BASE}/items/{ITEM_ID}"` |
| `"/api/knowledge/items/not-a-uuid"` | `f"/api/knowledge/bases/{BASE}/items/not-a-uuid"` |

fake 函数签名改为接受库名（**所有**同名桩都要改，不只下面这一处）：

```python
# ingest（1 处；空点测试里的 fail 桩不会被调用，不用改）
monkeypatch.setattr(
    knowledge, "upsert", lambda points, *, collection=None: captured.extend(points)
)

# search（3 处：test_search_returns_hits / defaults_top_k / reports_value_error）
def fake_retrieve(question, *, top_k=None, collection=None):
    calls["question"] = question
    calls["top_k"] = top_k
    calls["collection"] = collection
    return [{"text": "甲", "source": "a.txt", "score": 0.9}]

# items（5 个测试里的 list_points 与 count_points 桩全部要加 collection=None）
def fake_list_points(limit, *, offset=None, collection=None):
    captured["limit"] = limit
    captured["offset"] = offset
    captured["collection"] = collection
    return [_record("uuid-1", "甲")], "uuid-2"

monkeypatch.setattr(
    knowledge, "count_points", lambda *, collection=None: 5
)

# delete（2 处：removes_point / missing_returns_404）与 clear（2 处）
monkeypatch.setattr(
    knowledge, "delete_points", lambda ids, *, collection=None: captured.update(
        ids=ids, collection=collection
    ) or 1
)
monkeypatch.setattr(
    knowledge, "clear_points", lambda *, collection=None: 7
)
```

断言调整：

- `test_ingest_writes_points_with_stable_ids` 的期望响应改为 `{"written": 2, "collection": BASE}`，并删掉函数内已不用的 `from app.core.config import config`。
- `test_ingest_empty_points_skips_storage` 的期望响应改为 `{"written": 0, "collection": BASE}`，同样删掉函数内的 `config` 导入。
- `test_items_returns_first_page` 的 `captured` 期望加上 `"collection": BASE`。
- `test_search_returns_hits` 的 `calls` 期望加上 `"collection": BASE`。
- `test_delete_item_removes_point` 断言 `captured == {"ids": [ITEM_ID], "collection": BASE}`。
- `test_clear_items_returns_deleted_count` 的 fake 返回 7 保持不变。

- [x] **Step 3: 追加未知库 404 测试**

```python
def test_scoped_endpoints_return_404_for_unknown_base(monkeypatch):
    monkeypatch.setattr(knowledge, "collection_exists", lambda name: False)

    requests = [
        ("get", "/api/knowledge/bases/nope/items", {}),
        ("delete", "/api/knowledge/bases/nope/items", {}),
        ("delete", f"/api/knowledge/bases/nope/items/{ITEM_ID}", {}),
        ("post", "/api/knowledge/bases/nope/search", {"json": {"question": "问题"}}),
        (
            "post",
            "/api/knowledge/bases/nope/ingest",
            {"json": {"source": "a.txt", "points": []}},
        ),
    ]
    for method, path, kwargs in requests:
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code == 404
        assert response.json()["detail"] == "知识库不存在"
```

- [x] **Step 4: 运行测试确认失败再通过**

Run: `uv run --with pytest python -m pytest tests/test_knowledge_api.py -q`

Expected: 第一次运行应为 FAIL（旧路径已删、新路径未齐或 fake 签名不匹配）。修正到全部 PASS。

- [x] **Step 5: 确认后端没有旧路径残留**

前端此时还没迁移（Task 8 才改），所以只查后端与测试：

Run: `grep -rn '"/api/knowledge/\(ingest\|search\|items\)' app/api app/rag tests || true`

Expected: 无输出。

---

## Task 6: 前端纯函数

**Files:**
- Modify: `app/static/knowledge.js`
- Test: `tests/knowledge.test.js`

**Interfaces:**
- Produces:
  - `MAX_BASE_NAME_LEN = 32`
  - `buildBasePath(name) -> str`：`/api/knowledge/bases/<encodeURIComponent(name)>`
  - `buildItemPath(name, id) -> str`：`<base>/items/<encodeURIComponent(id)>`
  - `validateBaseName(name) -> str | null`
  - `baseLabel(base) -> str`：`名称（N 块）`
  - `baseDeleteConfirmText(name, count) -> str`
- 本任务只新增函数：`buildDeleteItemPath` 与其调用方 `requestDeleteItem` 留到 Task 8 一并删除，避免中间态出现悬空引用；`clearConfirmText` 全程保留（「清空全部」仍用）。

- [x] **Step 1: 更新导入并追加失败测试**

`tests/knowledge.test.js` 顶部导入改为：

```js
const {
  SUPPORTED_SUFFIXES,
  EMBED_DIM,
  MODE_LABELS,
  MAX_CHUNK_SIZE,
  isSupportedFile,
  isChunkMode,
  validateChunkParams,
  buildSplitBody,
  buildEmbedBody,
  buildIngestBody,
  MAX_EMBED_CHUNKS,
  MAX_SEARCH_TOP_K,
  buildSearchBody,
  validateSearchInput,
  ITEM_PAGE_SIZE,
  buildItemsQuery,
  buildDeleteItemPath,
  MAX_BASE_NAME_LEN,
  buildBasePath,
  buildItemPath,
  validateBaseName,
  baseLabel,
  baseDeleteConfirmText,
  clearConfirmText,
  formatBytes,
  readError,
} = require("../app/static/knowledge.js");
```

保留 `buildDeleteItemPath` 与 `clearConfirmText` 的导入及各自用例，然后追加：

```js
test("知识库名称上限与后端一致", () => {
  assert.strictEqual(MAX_BASE_NAME_LEN, 32);
});

test("知识库路径按段编码名称", () => {
  assert.strictEqual(
    buildBasePath("产品 库"),
    "/api/knowledge/bases/%E4%BA%A7%E5%93%81%20%E5%BA%93"
  );
  const uuid = "8f14e45f-ceea-467f-a62e-0b8f0e5f9a11";
  assert.strictEqual(
    buildItemPath("产品 库", uuid),
    `/api/knowledge/bases/%E4%BA%A7%E5%93%81%20%E5%BA%93/items/${uuid}`
  );
  assert.strictEqual(
    buildItemPath("a b", "x/y"),
    "/api/knowledge/bases/a%20b/items/x%2Fy"
  );
});

test("知识库名称校验", () => {
  assert.strictEqual(validateBaseName("产品文档"), null);
  assert.strictEqual(validateBaseName("  知识 库.v1  "), null);
  assert.match(validateBaseName("   "), /不能为空/);
  assert.match(validateBaseName("x".repeat(33)), /32/);
  assert.match(validateBaseName("a/b"), /不能包含 \//);
  assert.match(validateBaseName("a\u0000b"), /控制字符/);
  assert.match(validateBaseName("a\u007fb"), /控制字符/);
});

test("知识库选项与删除确认文案", () => {
  assert.strictEqual(baseLabel({ name: "产品库", count: 3 }), "产品库（3 块）");
  assert.strictEqual(
    baseDeleteConfirmText("产品库", 3),
    "确定删除知识库「产品库」？其中 3 块将一并删除，不可撤销。"
  );
});
```

- [x] **Step 2: 运行测试确认失败**

Run: `node --test tests/knowledge.test.js`

Expected: FAIL，`MAX_BASE_NAME_LEN`/`buildBasePath` 等为 `undefined`。

- [x] **Step 3: 修改 `app/static/knowledge.js` 的纯函数区**

在现有 `buildDeleteItemPath` / `clearConfirmText` 之后加入：

```js
  const MAX_BASE_NAME_LEN = 32;

  function buildBasePath(name) {
    return `/api/knowledge/bases/${encodeURIComponent(String(name))}`;
  }

  function buildItemPath(name, id) {
    return `${buildBasePath(name)}/items/${encodeURIComponent(String(id))}`;
  }

  function validateBaseName(name) {
    const value = String(name).trim();
    if (!value) return "知识库名称不能为空";
    if (value.length > MAX_BASE_NAME_LEN) {
      return `知识库名称不能超过 ${MAX_BASE_NAME_LEN} 个字符`;
    }
    if (value.includes("/")) return "知识库名称不能包含 /";
    for (const char of value) {
      const code = char.codePointAt(0);
      if (code < 32 || code === 127) return "知识库名称不能包含控制字符";
    }
    return null;
  }

  function baseLabel(base) {
    return `${base.name}（${base.count} 块）`;
  }

  function baseDeleteConfirmText(name, count) {
    return `确定删除知识库「${name}」？其中 ${count} 块将一并删除，不可撤销。`;
  }
```

把常量放到文件顶部其余常量旁，函数放到 `buildItemsQuery` 之后。

导出对象中保留 `buildDeleteItemPath` 与 `clearConfirmText`（前者与 `requestDeleteItem` 留到 Task 8 一并删除），加入：

```js
    MAX_BASE_NAME_LEN,
    buildBasePath,
    buildItemPath,
    validateBaseName,
    baseLabel,
    baseDeleteConfirmText,
```

- [x] **Step 4: 运行测试确认通过**

Run: `node --test tests/knowledge.test.js`

Expected: PASS（全部通过）。

---

## Task 7: 页面「0 · 知识库」工具条

**Files:**
- Modify: `app/templates/knowledge.html`
- Modify: `app/static/knowledge.css`

**Interfaces:**
- Produces DOM：
  - `#base-select`、`#base-name`、`#base-create`、`#base-delete`
  - `#base-meta`、`#base-status`、`#base-error`

- [x] **Step 1: 在 `knowledge.html` 的 `demo-note` 之后插入**

```html
    <section class="panel" aria-labelledby="bases-title">
      <div class="queue-head">
        <h2 id="bases-title">0 · 知识库</h2>
        <div class="panel-actions">
          <button id="base-delete" class="ghost danger" type="button" disabled>删除当前库</button>
        </div>
      </div>
      <div class="base-bar">
        <label for="base-select" class="sr-only">当前知识库</label>
        <select id="base-select" class="base-select" disabled></select>
        <label for="base-name" class="sr-only">新建知识库名称</label>
        <input id="base-name" class="base-name" type="text" maxlength="32" placeholder="新建知识库名称" disabled>
        <button id="base-create" class="ghost" type="button" disabled>新建</button>
      </div>
      <p id="base-meta" class="param-hint" hidden></p>
      <p id="base-status" class="sr-only" role="status" aria-live="polite"></p>
      <p id="base-error" class="field-error" role="alert" hidden></p>
    </section>
```

- [x] **Step 2: 在 `knowledge.css` 末尾追加**

```css
.base-bar {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}

.base-select,
.base-name {
  font: inherit;
  font-size: 14px;
  color: var(--text);
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 7px 10px;
}

.base-select {
  min-width: 180px;
}

.base-name {
  flex: 1;
  min-width: 160px;
}

.base-select:focus-visible,
.base-name:focus-visible {
  outline: 2px solid var(--focus);
  outline-offset: 1px;
}

.base-select:disabled,
.base-name:disabled {
  opacity: 0.6;
}

#base-meta {
  margin: 8px 0 0;
}
```

- [x] **Step 3: 验证静态文件可渲染**

Run: `node --check app/static/knowledge.js && grep -c 'id="base-select"' app/templates/knowledge.html`

Expected: 语法检查通过，输出 `1`。

---

## Task 8: 前端基库状态与作用域接线

**Files:**
- Modify: `app/static/knowledge.js`

**Interfaces:**
- Consumes（纯函数）：`buildBasePath`、`buildItemPath`、`validateBaseName`、`baseLabel`、`baseDeleteConfirmText`
- Produces（行为）：
  - `loadBases({ prefer, force })`、`switchBase(name)`、`createBase()`、`deleteBase()`
  - `loadItems`、`runSearch`、`deleteItem`、`clearAllItems`、`run` 全部带当前库
  - `state.baseName / state.bases / state.baseToken / state.basesToken`

- [x] **Step 1: 增加 DOM 引用与状态**

在 `itemsMore` 引用之后加：

```js
    const baseSelect = doc.getElementById("base-select");
    const baseName = doc.getElementById("base-name");
    const baseCreate = doc.getElementById("base-create");
    const baseDelete = doc.getElementById("base-delete");
    const baseMeta = doc.getElementById("base-meta");
    const baseStatus = doc.getElementById("base-status");
    const baseError = doc.getElementById("base-error");
```

把初始 guard 改为：

```js
    if (
      !dropzone ||
      !input ||
      !queue ||
      !runButton ||
      !modeInput ||
      !baseSelect ||
      !baseName ||
      !baseCreate ||
      !baseDelete ||
      !baseError
    ) {
      return;
    }
```

状态对象增加：

```js
      bases: [],
      baseName: null,
      basesLoading: false,
      basesToken: 0,
      baseToken: 0,
```

- [x] **Step 2: 替换请求函数为按库作用域**

把 `requestIngest`、`requestSearch`、`requestItems`、`requestDeleteItem`、`requestClearItems` 替换为：

```js
    async function requestBases() {
      const response = await fetch("/api/knowledge/bases");
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    async function requestCreateBase(name) {
      const response = await fetch("/api/knowledge/bases", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    async function requestDeleteBase(name) {
      const response = await fetch(buildBasePath(name), { method: "DELETE" });
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    async function requestIngest(base, source, points) {
      const response = await fetch(`${buildBasePath(base)}/ingest`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildIngestBody(source, points)),
      });
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    async function requestSearch(base, question, topK) {
      const response = await fetch(`${buildBasePath(base)}/search`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildSearchBody(question, topK)),
      });
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    async function requestItems(base, limit, offset) {
      const response = await fetch(
        `${buildBasePath(base)}/items${buildItemsQuery(limit, offset)}`
      );
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    async function requestDeleteItem(base, id) {
      const response = await fetch(buildItemPath(base, id), {
        method: "DELETE",
      });
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    async function requestClearItems(base) {
      const response = await fetch(`${buildBasePath(base)}/items`, {
        method: "DELETE",
      });
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }
```

替换后 `buildDeleteItemPath` 已无调用方：删除该函数定义与导出项，并删除 `tests/knowledge.test.js` 里它的导入和 2 个用例。

- [x] **Step 3: 加基库渲染与加载函数**

在 `updateItemsControls` 之前加：

```js
    function renderBases() {
      baseSelect.replaceChildren();
      for (const base of state.bases) {
        const option = doc.createElement("option");
        option.value = base.name;
        option.textContent = baseLabel(base);
        baseSelect.append(option);
      }
      if (state.baseName) baseSelect.value = state.baseName;
      baseMeta.hidden = state.bases.length === 0;
      baseMeta.textContent = `共 ${state.bases.length} 个知识库`;
    }

    function resetItemsView(message) {
      // 作废正在进行的条目请求，否则 itemsLoading 早退会让新库永远不加载
      state.itemsToken += 1;
      state.itemsLoading = false;
      state.itemsNextOffset = null;
      state.itemsTotal = 0;
      itemsList.replaceChildren();
      itemsList.hidden = true;
      itemsMeta.hidden = true;
      itemsEmpty.hidden = false;
      itemsEmpty.textContent = message || "知识库还是空的";
      itemsStatus.textContent = "";
      showError(itemsError, "");
      updateItemsControls();
    }

    async function loadBases({ prefer = null, force = false } = {}) {
      if (state.basesLoading) return;
      const token = ++state.basesToken;
      state.basesLoading = true;
      refreshControls();
      try {
        const data = await requestBases();
        if (token !== state.basesToken) return;
        state.bases = data.bases;
        const names = data.bases.map((base) => base.name);
        let next = force ? prefer : state.baseName;
        if (!names.includes(next)) {
          next = names.includes(prefer)
            ? prefer
            : names.includes("knowledge")
              ? "knowledge"
              : names[0] || null;
        }
        const changed = next !== state.baseName;
        state.baseName = next;
        renderBases();
        showError(baseError, "");
        if (changed) {
          state.baseToken += 1;
          clearSearchOutput();
          resetItemsView(next ? "知识库还是空的" : "还没有知识库");
        }
      } catch (err) {
        showError(baseError, err.message);
      } finally {
        if (token === state.basesToken) {
          state.basesLoading = false;
          refreshControls();
        }
      }
    }

    async function switchBase(name) {
      if (!name || name === state.baseName) return;
      if (state.running || state.uploading > 0 || state.basesLoading) {
        baseSelect.value = state.baseName || "";
        return;
      }
      state.baseName = name;
      state.baseToken += 1;
      clearSearchOutput();
      resetItemsView("知识库还是空的");
      refreshControls();
      await loadItems({ reset: true });
    }

    async function createBase() {
      if (state.basesLoading || state.running || state.uploading > 0) return;
      const error = validateBaseName(baseName.value);
      if (error) {
        showError(baseError, error);
        return;
      }
      const clean = baseName.value.trim();
      try {
        await requestCreateBase(clean);
        baseName.value = "";
        baseStatus.textContent = `已创建知识库「${clean}」`;
        await loadBases({ prefer: clean, force: true });
        await loadItems({ reset: true });
      } catch (err) {
        showError(baseError, err.message);
      }
    }

    async function deleteBase() {
      const base = state.baseName;
      if (!base || state.basesLoading || state.itemsDeleting) return;
      const info = state.bases.find((item) => item.name === base);
      const count = info ? info.count : 0;
      if (!root.confirm(baseDeleteConfirmText(base, count))) return;

      state.baseToken += 1;
      try {
        const data = await requestDeleteBase(base);
        state.baseName = null;
        baseStatus.textContent = `已删除知识库「${base}」（${data.deleted} 块）`;
        clearSearchOutput();
        resetItemsView("知识库还是空的");
        await loadBases();
        if (state.baseName) await loadItems({ reset: true });
      } catch (err) {
        showError(baseError, err.message);
      }
    }
```

- [x] **Step 4: 更新 `refreshControls`**

在现有 `refreshControls` 里加入：

```js
      const hasBase = Boolean(state.baseName);
      const baseBusy =
        state.basesLoading || state.running || state.uploading > 0;
      runButton.disabled =
        state.running ||
        state.uploading > 0 ||
        !hasBase ||
        !hasReady ||
        Boolean(error);
      baseSelect.disabled = baseBusy || state.bases.length === 0;
      baseName.disabled = baseBusy;
      baseCreate.disabled = baseBusy;
      baseDelete.disabled = baseBusy || !hasBase;
      // 空态下检索表单整体禁用（spec「检索表单禁用」）
      searchQuestion.disabled = state.searching || !hasBase;
      searchTopK.disabled = state.searching || !hasBase;
      searchSubmit.disabled = state.searching || !hasBase;
```

并把原来的 `dropzone` / `input` 禁用条件都加上 `|| !hasBase`：

```js
      dropzone.classList.toggle(
        "is-disabled",
        state.running || state.uploading > 0 || !hasBase
      );
      dropzone.setAttribute(
        "aria-disabled",
        state.running || state.uploading > 0 || !hasBase ? "true" : "false"
      );
      input.disabled = state.running || state.uploading > 0 || !hasBase;
```

- [x] **Step 5: 让 `loadItems` 带库与 token**

在 `loadItems` 的 `if (state.itemsLoading) return;` 之后、`const token = ...` 之前加：

```js
      const base = state.baseName;
      if (!base) {
        resetItemsView("还没有知识库");
        return;
      }
      const baseToken = state.baseToken;
```

把请求改为：

```js
        const data = await requestItems(
          base,
          ITEM_PAGE_SIZE,
          reset ? null : state.itemsNextOffset
        );
        if (token !== state.itemsToken || baseToken !== state.baseToken) return;
```

在成功分支恢复空文案：

```js
        itemsEmpty.textContent = "知识库还是空的";
```

在 reset 分支保留现有清空逻辑；在 catch 里遇到库被删（消息为 `知识库不存在`）时顺带刷新库列表：

```js
      } catch (err) {
        if (token !== state.itemsToken) return;
        if (err.message === "知识库不存在") loadBases({ force: true });
        itemsStatus.textContent = "";
        showError(itemsError, err.message);
      }
```

- [x] **Step 6: 让 `deleteItem` / `clearAllItems` 带库**

两个函数开头都加：

```js
      const base = state.baseName;
      if (!base) return;
      const baseToken = state.baseToken;
```

请求改为 `requestDeleteItem(base, id)` / `requestClearItems(base)`；await 之后先恢复删除态、再判 token（顺序不能反，否则切库时旧响应会留下 `itemsDeleting=true`，条目控件永久禁用）：

```js
        state.itemsDeleting = false;
        updateItemsControls();
        if (baseToken !== state.baseToken) return;
```

成功后在 `loadItems({ reset: true })` 之后补：

```js
        await loadBases();
```

- [x] **Step 7: 让检索带库**

`runSearch` 开头加：

```js
      const base = state.baseName;
      if (!base) {
        clearSearchOutput();
        showError(searchError, "请先创建或选择知识库");
        return;
      }
      const baseToken = state.baseToken;
```

请求改为 `requestSearch(base, question, topK)`；await 后加：

```js
        if (baseToken !== state.baseToken) return;
```

catch 里同样处理库被删：

```js
      } catch (err) {
        searchStatus.hidden = true;
        if (err.message === "知识库不存在") loadBases({ force: true });
        showError(searchError, err.message);
      }
```

同时改 `setSearching`，让它也遵循「无库禁用」：

```js
    function setSearching(flag) {
      state.searching = flag;
      const disabled = flag || !state.baseName;
      searchQuestion.disabled = disabled;
      searchTopK.disabled = disabled;
      searchSubmit.disabled = disabled;
      searchSubmit.textContent = flag ? "检索中…" : "检索";
    }
```

- [x] **Step 8: 让入库带库**

在 `run()` 开头、参数校验之后加：

```js
      const base = state.baseName;
      if (!base) return;
```

把 `await requestIngest(item.name, points)` 改为：

```js
            await requestIngest(base, item.name, points);
```

在 `finally` 块里补：

```js
        loadBases();
        if (state.baseName === base) loadItems({ reset: true });
```

- [x] **Step 9: 绑定工具条事件并初始化**

在 items 绑定块之后加：

```js
    if (baseSelect && baseName && baseCreate && baseDelete) {
      baseSelect.addEventListener("change", () => switchBase(baseSelect.value));
      baseCreate.addEventListener("click", createBase);
      baseDelete.addEventListener("click", deleteBase);
      baseName.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          createBase();
        }
      });
    }
```

初始化部分（`refreshControls(); renderQueue(); resetPreview(null);` 附近）改为：

```js
    refreshControls();
    renderQueue();
    resetPreview(null);
    loadBases().then(() => {
      if (state.baseName) loadItems({ reset: true });
      else resetItemsView("还没有知识库");
    });
```

- [x] **Step 10: 语法与单元测试**

Run: `node --check app/static/knowledge.js && node --test tests/*.test.js`

Expected: 语法通过；54 个测试全部 PASS（52 原有 − 2 个 buildDeleteItemPath 用例 + 4 个新用例）。

再确认前端不再引用旧作用域路径：

Run: `grep -rn 'api/knowledge/\(ingest\|search\|items\)' app/static app/templates || true`

Expected: 无输出（`buildItemsQuery` 里的相对 query 拼接不算路径）。

---

## Task 9: 浏览器 e2e、文档与全量回归

**Files:**
- Modify: `docs/rag-environment.md`
- 无新增源码文件

**Interfaces:**
- Consumes: 全部已完成接口与页面

- [x] **Step 1: 启动隔离服务**

```bash
TMPD=$(mktemp -d /tmp/fastapi-bases-e2e.XXXXXX)
echo "$TMPD" > /tmp/fastapi-bases-e2e.current
RAG_QDRANT_PATH="$TMPD" uv run uvicorn app.main:app --host 127.0.0.1 --port 8011 > /tmp/fastapi-bases-e2e.log 2>&1
```

（用后台方式运行上面最后一条 uvicorn 命令，否则会阻塞后续步骤；8000 端口的开发服务会占用 `.qdrant`，所以这里必须用独立端口 + 临时路径。）

确认：`curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:8011/api/knowledge/bases"` 返回 200。

- [x] **Step 2: 通过 API 建库并灌数据**

```bash
uv run python - <<'PY'
import json
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:8011"


def call(method, path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data else {},
    )
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)


def base_path(name):
    return "/api/knowledge/bases/" + urllib.parse.quote(name)


for name in ("knowledge", "产品库", "技术库"):
    print(call("POST", "/api/knowledge/bases", {"name": name}))


def seed(base, source, texts):
    chunks = [
        {"index": i, "chars": len(text), "text": text}
        for i, text in enumerate(texts)
    ]
    embed = call(
        "POST",
        "/api/knowledge/embed",
        {"source": source, "chunks": chunks},
    )
    print(
        call(
            "POST",
            base_path(base) + "/ingest",
            {"source": source, "points": embed["chunks"]},
        )
    )


seed("产品库", "product.txt", ["产品块 0：产品需求说明。", "产品块 1：产品验收标准。"])
seed("技术库", "tech.txt", ["技术块 0：接口设计说明。", "技术块 1：数据库表结构。"])

for name in ("knowledge", "产品库", "技术库"):
    data = call("GET", base_path(name) + "/items")
    print(name, "total", data["total"])
PY
```

Expected：三个库创建成功；产品库/技术库 total 各 2，knowledge total 0。

- [x] **Step 3: 浏览器验证**

1. 打开 `http://127.0.0.1:8011/knowledge`，等待「共 3 个知识库」。
2. 选中「产品库」：条目显示 2 块，均为 `product.txt`。
3. 在检索框输入「产品需求」，提交：结果只出现产品库块。
4. 切换到「技术库」：条目变为 2 块 `tech.txt`；检索结果已被清空。
5. 检索「接口设计」：只出现技术库块。
6. 删除「产品库」（`evaluate_script` 里临时把 `window.confirm` 覆盖为 `() => true`）：库列表变 2 个，选中回退到 `knowledge`，条目显示「知识库还是空的」，技术库仍为 2 块。
7. 删除 `knowledge` 与技术库后：条目区显示「还没有知识库」，上传区带 `is-disabled`，检索按钮禁用，「新建」仍可用。
8. `list_console_messages`（error/warn）无输出；`list_network_requests` 中作用域请求均为 200/404 符合预期。

- [x] **Step 4: 更新 `docs/rag-environment.md`**

- 顶部状态与范围：把「单库」表述改为多知识库。
- 「知识库预览接口」表格替换为：

```markdown
| 接口 | 说明 |
| --- | --- |
| `GET /api/knowledge/bases` | 列出知识库与块数：`{bases:[{name, count}]}` |
| `POST /api/knowledge/bases` | `{name}`，创建空库；重名 409，非法名 422 |
| `DELETE /api/knowledge/bases/{name}` | 删除整个库，返回 `{deleted: n}`（删前块数）；不存在 404 |
| `POST /api/knowledge/bases/{name}/ingest` | 把 `/embed` 返回的点写入指定库 |
| `POST /api/knowledge/bases/{name}/search` | 只检索指定库，返回 `{count, hits}` |
| `GET /api/knowledge/bases/{name}/items` | 指定库的块列表，游标分页 |
| `DELETE /api/knowledge/bases/{name}/items` | 清空指定库，保留集合 |
| `DELETE /api/knowledge/bases/{name}/items/{id}` | 删除指定库的单个块 |
| `POST /api/knowledge/upload` | 上传解析（与库无关） |
| `POST /api/knowledge/split` | 切分（与库无关） |
| `POST /api/knowledge/embed` | 向量化（与库无关） |
```

- 模块段落更新 `store.py` 与 `pipeline.py` 的签名说明。
- 注意事项补：库名即集合名、允许中文、删库不可恢复、切换库时队列保留。
- 把「RAG_COLLECTION」说明改为「缺省库名，仅脚本兼容」。

- [x] **Step 5: 清理隔离环境**

```bash
PID=$(lsof -ti tcp:8011)
[ -n "$PID" ] && kill $PID
TMPD=$(cat /tmp/fastapi-bases-e2e.current)
rm -rf "$TMPD" /tmp/fastapi-bases-e2e.current /tmp/fastapi-bases-e2e.log
```

- [x] **Step 6: 全量回归**

Run: `uv run --with pytest python -m pytest -q`

Expected: 全部 PASS（原 164 + 新增用例）。

Run: `node --test tests/*.test.js`

Expected: 全部 PASS。

Run: `uvx ruff check app tests --output-format concise`

Expected: 只出现原有的 9 条告警，无新增行。

- [x] **Step 7: 报告**

输出：新增/修改文件列表、pytest 与 node 的数量、e2e 观测到的库切换/隔离/空态现象、隐藏标签页无法截图需用户目视确认的说明。不提交 git。
```
