import json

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


def _epub_bytes() -> bytes:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr(
            "META-INF/container.xml",
            """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>""",
        )
        archive.writestr(
            "OEBPS/content.opf",
            """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x</dc:identifier><dc:title>测试书</dc:title><dc:language>zh</dc:language></metadata>
<manifest><item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/></manifest>
<spine><itemref idref="c1"/></spine></package>""",
        )
        archive.writestr(
            "OEBPS/ch1.xhtml",
            """<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>一</title></head><body><h1>第一章</h1><p>内容一</p></body></html>""",
        )
    return buffer.getvalue()


def test_upload_epub_returns_chapter_markdown():
    response = client.post(
        "/api/knowledge/upload",
        files={"file": ("book.epub", _epub_bytes(), "application/epub+zip")},
    )

    assert response.status_code == 200
    assert response.json()["text"] == "# 第一章\n\n内容一"


def test_upload_epub_zip_renames_to_epub():
    response = client.post(
        "/api/knowledge/upload",
        files={"file": ("book.epub.zip", _epub_bytes(), "application/zip")},
    )

    assert response.status_code == 200
    assert response.json()["name"] == "book.epub"
    assert response.json()["text"] == "# 第一章\n\n内容一"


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


def test_upload_rejects_parsed_text_over_split_limit(monkeypatch):
    monkeypatch.setattr(knowledge, "MAX_SPLIT_TEXT", 8)

    response = client.post(
        "/api/knowledge/upload",
        files={"file": ("note.txt", b"0123456789", "text/plain")},
    )

    assert response.status_code == 413
    assert "字符上限" in response.json()["detail"]


def test_upload_accepts_file_at_limit(monkeypatch):
    monkeypatch.setattr(knowledge, "MAX_UPLOAD_BYTES", 8)

    response = client.post(
        "/api/knowledge/upload",
        files={"file": ("note.txt", b"01234567", "text/plain")},
    )

    assert response.status_code == 200
    assert response.json()["chars"] == 8


def test_upload_rejects_non_utf8_txt():
    response = client.post(
        "/api/knowledge/upload",
        files={"file": ("note.txt", b"\xff\xfe\xfa", "text/plain")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "解析失败：文件内容无法解析"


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
    assert response.json()["detail"] == "解析失败：文件内容无法解析"
    assert "/" not in response.json()["detail"]


def test_split_line_mode():
    response = client.post(
        "/api/knowledge/split",
        json={"text": "aaaa\nbbbb\ncccc", "mode": "line", "size": 10, "overlap": 0},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["chunk_count"] == 2
    assert data["char_count"] == 14
    assert data["chunks"] == [
        {"index": 0, "chars": 9, "text": "aaaa\nbbbb"},
        {"index": 1, "chars": 4, "text": "cccc"},
    ]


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


def test_split_rejects_oversized_size():
    response = client.post(
        "/api/knowledge/split",
        json={"text": "abc", "mode": "fixed", "size": 8001, "overlap": 0},
    )

    assert response.status_code == 422


def test_split_rejects_overlong_text_with_chinese_message(monkeypatch):
    monkeypatch.setattr(knowledge_schema, "MAX_SPLIT_TEXT", 4)

    response = client.post(
        "/api/knowledge/split",
        json={"text": "abcde", "mode": "fixed", "size": 4, "overlap": 1},
    )

    assert response.status_code == 422
    assert "字符上限" in response.json()["detail"][0]["msg"]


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
    detail = response.json()["detail"]
    assert "块数" in detail
    assert "3" in detail


def test_split_rejects_amplified_request():
    response = client.post(
        "/api/knowledge/split",
        json={
            "text": "a" * 32000,
            "mode": "fixed",
            "size": 8000,
            "overlap": 7999,
        },
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "块数" in detail
    assert "10000" in detail


def test_split_allows_long_whitespace_tail():
    response = client.post(
        "/api/knowledge/split",
        json={
            "text": "x" * 100 + " " * 1_000_050,
            "mode": "line",
            "size": 100,
            "overlap": 0,
        },
    )

    assert response.status_code == 200
    assert response.json()["chunk_count"] == 1


def test_split_rejects_expensive_windows():
    response = client.post(
        "/api/knowledge/split",
        json={
            "text": "x" + " " * 99_999,
            "mode": "line",
            "size": 8000,
            "overlap": 7999,
        },
    )

    assert response.status_code == 400
    assert "代价" in response.json()["detail"]


def _chunk(index: int, text: str) -> dict:
    return {"index": index, "chars": len(text), "text": text}


def test_embed_returns_vector_points(monkeypatch):
    from app.rag.embedding import EMBED_DIM

    calls = []

    def fake_embed(texts):
        calls.append(texts)
        return [[float(len(text)), 1.0] for text in texts]

    monkeypatch.setattr(knowledge, "embed_texts", fake_embed)

    response = client.post(
        "/api/knowledge/embed",
        json={
            "source": "note.txt",
            "chunks": [_chunk(0, "ab"), _chunk(1, "abc")],
        },
    )

    assert response.status_code == 200
    assert calls == [["ab", "abc"]]
    assert response.json() == {
        "dim": 2,
        "count": 2,
        "chunks": [
            {
                "id": 0,
                "vector": [2.0, 1.0],
                "payload": {"source": "note.txt", "text": "ab"},
            },
            {
                "id": 1,
                "vector": [3.0, 1.0],
                "payload": {"source": "note.txt", "text": "abc"},
            },
        ],
    }


def test_embed_empty_chunks_returns_zero_without_model(monkeypatch):
    from app.rag.embedding import EMBED_DIM

    def fail(_texts):
        raise AssertionError("空块不应调用 embedding")

    monkeypatch.setattr(knowledge, "embed_texts", fail)

    response = client.post("/api/knowledge/embed", json={"chunks": []})

    assert response.status_code == 200
    assert response.json() == {"dim": EMBED_DIM, "count": 0, "chunks": []}


def test_embed_rejects_too_many_chunks():
    limit = knowledge_schema.MAX_EMBED_CHUNKS

    response = client.post(
        "/api/knowledge/embed",
        json={"chunks": [_chunk(index, "a") for index in range(limit + 1)]},
    )

    assert response.status_code == 422
    assert "块数" in response.json()["detail"][0]["msg"]


def test_embed_rejects_overlong_text(monkeypatch):
    monkeypatch.setattr(knowledge_schema, "MAX_EMBED_TEXT", 4)

    response = client.post(
        "/api/knowledge/embed", json={"chunks": [_chunk(0, "abcde")]}
    )

    assert response.status_code == 422
    assert "字符上限" in response.json()["detail"][0]["msg"]


def test_embed_reports_value_error_as_400(monkeypatch):
    def fake_embed(_texts):
        raise ValueError("模型未就绪")

    monkeypatch.setattr(knowledge, "embed_texts", fake_embed)

    response = client.post(
        "/api/knowledge/embed", json={"chunks": [_chunk(0, "ab")]}
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "模型未就绪"


def _embed_events(response) -> list[dict]:
    return [
        json.loads(line)
        for line in response.text.splitlines()
        if line.strip()
    ]


def test_embed_stream_reports_progress_per_batch(monkeypatch):
    calls = []

    def fake_embed(texts):
        calls.append(texts)
        return [[float(len(text)), 1.0] for text in texts]

    monkeypatch.setattr(knowledge, "embed_texts", fake_embed)
    monkeypatch.setattr(knowledge, "EMBED_BATCH_SIZE", 2)

    response = client.post(
        "/api/knowledge/embed/stream",
        json={
            "source": "note.txt",
            "chunks": [_chunk(index, "abc") for index in range(5)],
        },
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    assert calls == [["abc", "abc"], ["abc", "abc"], ["abc"]]
    events = _embed_events(response)
    assert events[:-1] == [
        {"type": "progress", "done": 2, "total": 5},
        {"type": "progress", "done": 4, "total": 5},
        {"type": "progress", "done": 5, "total": 5},
    ]
    assert events[-1] == {
        "type": "done",
        "dim": 2,
        "count": 5,
        "chunks": [
            {
                "id": index,
                "vector": [3.0, 1.0],
                "payload": {"source": "note.txt", "text": "abc"},
            }
            for index in range(5)
        ],
    }


def test_embed_stream_empty_chunks_skips_model(monkeypatch):
    def fail(_texts):
        raise AssertionError("空块不应调用 embedding")

    monkeypatch.setattr(knowledge, "embed_texts", fail)

    response = client.post("/api/knowledge/embed/stream", json={"chunks": []})

    assert response.status_code == 200
    assert _embed_events(response) == [
        {"type": "done", "dim": 512, "count": 0, "chunks": []}
    ]


def test_embed_stream_emits_error_event_on_value_error(monkeypatch):
    def fake_embed(_texts):
        raise ValueError("模型未就绪")

    monkeypatch.setattr(knowledge, "embed_texts", fake_embed)

    response = client.post(
        "/api/knowledge/embed/stream",
        json={"source": "note.txt", "chunks": [_chunk(0, "ab")]},
    )

    assert response.status_code == 200
    assert _embed_events(response) == [
        {"type": "error", "detail": "模型未就绪"}
    ]


def test_embed_stream_rejects_too_many_chunks():
    limit = knowledge_schema.MAX_EMBED_CHUNKS

    response = client.post(
        "/api/knowledge/embed/stream",
        json={"chunks": [_chunk(index, "a") for index in range(limit + 1)]},
    )

    assert response.status_code == 422
    assert "块数" in response.json()["detail"][0]["msg"]


def _point(index: int, text: str, dim: int = 512) -> dict:
    return {
        "id": index,
        "vector": [0.0] * dim,
        "payload": {"source": "note.txt", "text": text},
    }


def test_ingest_writes_points_with_stable_ids(monkeypatch):
    from uuid import NAMESPACE_URL, uuid5

    captured = []
    monkeypatch.setattr(
        knowledge, "upsert", lambda points, *, collection=None: captured.extend(points)
    )

    response = client.post(
        f"/api/knowledge/bases/{BASE}/ingest",
        json={"source": "note.txt", "points": [_point(0, "ab"), _point(1, "abc")]},
    )

    assert response.status_code == 200
    assert response.json() == {
        "written": 2,
        "collection": BASE,
    }
    assert [point.id for point in captured] == [
        str(uuid5(NAMESPACE_URL, "note.txt#0")),
        str(uuid5(NAMESPACE_URL, "note.txt#1")),
    ]
    assert captured[0].payload == {
        "source": "note.txt",
        "text": "ab",
        "index": 0,
    }
    assert len(captured[0].vector) == 512


def test_ingest_empty_points_skips_storage(monkeypatch):
    def fail(_points):
        raise AssertionError("空点列表不应写入 Qdrant")

    monkeypatch.setattr(knowledge, "upsert", fail)

    response = client.post(
        f"/api/knowledge/bases/{BASE}/ingest", json={"source": "note.txt", "points": []}
    )

    assert response.status_code == 200
    assert response.json() == {"written": 0, "collection": BASE}


def test_ingest_rejects_wrong_vector_dim():
    response = client.post(
        f"/api/knowledge/bases/{BASE}/ingest",
        json={"source": "note.txt", "points": [_point(0, "ab", dim=511)]},
    )

    assert response.status_code == 422
    assert "向量维度" in response.json()["detail"][0]["msg"]


def test_ingest_rejects_duplicate_ids():
    response = client.post(
        f"/api/knowledge/bases/{BASE}/ingest",
        json={"source": "note.txt", "points": [_point(0, "a"), _point(0, "b")]},
    )

    assert response.status_code == 422
    assert "重复" in response.json()["detail"][0]["msg"]


def test_ingest_rejects_missing_text():
    point = _point(0, "a")
    point["payload"] = {"source": "note.txt"}

    response = client.post(
        f"/api/knowledge/bases/{BASE}/ingest",
        json={"source": "note.txt", "points": [point]},
    )

    assert response.status_code == 422
    assert "text" in response.json()["detail"][0]["msg"]


def test_ingest_rejects_blank_source():
    response = client.post(
        f"/api/knowledge/bases/{BASE}/ingest",
        json={"source": "", "points": [_point(0, "a")]},
    )

    assert response.status_code == 422


def test_ingest_rejects_too_many_points():
    limit = knowledge_schema.MAX_EMBED_CHUNKS
    points = [_point(index, "a") for index in range(limit + 1)]

    response = client.post(
        f"/api/knowledge/bases/{BASE}/ingest",
        json={"source": "note.txt", "points": points},
    )

    assert response.status_code == 422
    assert "块数" in response.json()["detail"][0]["msg"]


def test_search_returns_hits(monkeypatch):
    calls = {}

    def fake_retrieve(question, *, top_k=None, collection=None):
        calls["question"] = question
        calls["top_k"] = top_k
        calls["collection"] = collection
        return [{"text": "甲", "source": "a.txt", "score": 0.9}]

    monkeypatch.setattr(knowledge, "retrieve", fake_retrieve, raising=False)

    response = client.post(
        f"/api/knowledge/bases/{BASE}/search", json={"question": " 问题 ", "top_k": 3}
    )

    assert response.status_code == 200
    assert calls == {"question": "问题", "top_k": 3, "collection": BASE}
    assert response.json() == {
        "count": 1,
        "hits": [{"text": "甲", "source": "a.txt", "score": 0.9}],
    }


def test_search_defaults_top_k(monkeypatch):
    calls = {}

    def fake_retrieve(_question, *, top_k=None, collection=None):
        calls["top_k"] = top_k
        return []

    monkeypatch.setattr(knowledge, "retrieve", fake_retrieve, raising=False)

    response = client.post(
        f"/api/knowledge/bases/{BASE}/search", json={"question": "问题"}
    )

    assert response.status_code == 200
    assert calls["top_k"] is None
    assert response.json() == {"count": 0, "hits": []}


def test_search_rejects_blank_question():
    response = client.post(
        f"/api/knowledge/bases/{BASE}/search", json={"question": "   "}
    )

    assert response.status_code == 422
    assert "问题" in response.json()["detail"][0]["msg"]


def test_search_rejects_missing_question():
    response = client.post(f"/api/knowledge/bases/{BASE}/search", json={})

    assert response.status_code == 422


def test_search_rejects_top_k_out_of_range():
    for top_k in (0, 21):
        response = client.post(
            f"/api/knowledge/bases/{BASE}/search",
            json={"question": "问题", "top_k": top_k},
        )
        assert response.status_code == 422


def test_search_reports_value_error_as_400(monkeypatch):
    def fake_retrieve(_question, *, top_k=None, collection=None):
        raise ValueError("模型未就绪")

    monkeypatch.setattr(knowledge, "retrieve", fake_retrieve, raising=False)

    response = client.post(
        f"/api/knowledge/bases/{BASE}/search", json={"question": "问题"}
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "模型未就绪"


def _record(point_id, text, source="a.txt", index=0):
    from qdrant_client.models import Record

    return Record(id=point_id, payload={"source": source, "text": text, "index": index})


def test_items_returns_first_page(monkeypatch):
    captured = {}

    def fake_list_points(limit, *, offset=None, collection=None):
        captured["limit"] = limit
        captured["offset"] = offset
        captured["collection"] = collection
        return [_record("uuid-1", "甲")], "uuid-2"

    monkeypatch.setattr(knowledge, "list_points", fake_list_points)
    monkeypatch.setattr(knowledge, "count_points", lambda *, collection=None: 5)

    response = client.get(f"/api/knowledge/bases/{BASE}/items", params={"limit": 2})

    assert response.status_code == 200
    assert captured == {"limit": 2, "offset": None, "collection": BASE}
    assert response.json() == {
        "total": 5,
        "count": 1,
        "next_offset": "uuid-2",
        "items": [{"id": "uuid-1", "source": "a.txt", "index": 0, "text": "甲"}],
    }


def test_items_uses_default_limit(monkeypatch):
    captured = {}

    def fake_list_points(limit, *, offset=None, collection=None):
        captured["limit"] = limit
        return [], None

    monkeypatch.setattr(knowledge, "list_points", fake_list_points)
    monkeypatch.setattr(knowledge, "count_points", lambda *, collection=None: 0)

    response = client.get(f"/api/knowledge/bases/{BASE}/items")

    assert response.status_code == 200
    assert captured["limit"] == knowledge_schema.DEFAULT_ITEMS_LIMIT


def test_items_converts_numeric_offset_to_int(monkeypatch):
    captured = {}

    def fake_list_points(limit, *, offset=None, collection=None):
        captured["offset"] = offset
        return [], None

    monkeypatch.setattr(knowledge, "list_points", fake_list_points)
    monkeypatch.setattr(knowledge, "count_points", lambda *, collection=None: 0)

    response = client.get(f"/api/knowledge/bases/{BASE}/items", params={"offset": "42"})

    assert response.status_code == 200
    assert captured["offset"] == 42


def test_items_keeps_uuid_offset_as_text(monkeypatch):
    captured = {}
    uuid = "8f14e45f-ceea-467f-a62e-0b8f0e5f9a11"

    def fake_list_points(limit, *, offset=None, collection=None):
        captured["offset"] = offset
        return [], None

    monkeypatch.setattr(knowledge, "list_points", fake_list_points)
    monkeypatch.setattr(knowledge, "count_points", lambda *, collection=None: 0)

    response = client.get(f"/api/knowledge/bases/{BASE}/items", params={"offset": uuid})

    assert response.status_code == 200
    assert captured["offset"] == uuid


def test_items_rejects_bad_limit():
    for limit in (0, knowledge_schema.MAX_ITEMS_LIMIT + 1):
        response = client.get(
            f"/api/knowledge/bases/{BASE}/items", params={"limit": limit}
        )
        assert response.status_code == 422


def test_items_empty_collection(monkeypatch):
    monkeypatch.setattr(
        knowledge,
        "list_points",
        lambda limit, *, offset=None, collection=None: ([], None),
    )
    monkeypatch.setattr(knowledge, "count_points", lambda *, collection=None: 0)

    response = client.get(f"/api/knowledge/bases/{BASE}/items")

    assert response.status_code == 200
    assert response.json() == {
        "total": 0,
        "count": 0,
        "next_offset": None,
        "items": [],
    }


ITEM_ID = "8f14e45f-ceea-467f-a62e-0b8f0e5f9a11"


def test_delete_item_removes_point(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        knowledge,
        "delete_points",
        lambda ids, *, collection=None: captured.update(
            ids=ids, collection=collection
        )
        or 1,
    )

    response = client.delete(f"/api/knowledge/bases/{BASE}/items/{ITEM_ID}")

    assert response.status_code == 200
    assert response.json() == {"deleted": 1}
    assert captured == {"ids": [ITEM_ID], "collection": BASE}


def test_delete_item_missing_returns_404(monkeypatch):
    monkeypatch.setattr(knowledge, "delete_points", lambda ids, *, collection=None: 0)

    response = client.delete(f"/api/knowledge/bases/{BASE}/items/{ITEM_ID}")

    assert response.status_code == 404
    assert response.json()["detail"] == "知识条目不存在"


def test_delete_item_rejects_non_uuid(monkeypatch):
    calls = []
    monkeypatch.setattr(
        knowledge,
        "delete_points",
        lambda ids, *, collection=None: calls.append(ids) or 1,
    )

    response = client.delete(f"/api/knowledge/bases/{BASE}/items/not-a-uuid")

    assert response.status_code == 404
    assert calls == []


def test_clear_items_returns_deleted_count(monkeypatch):
    monkeypatch.setattr(knowledge, "clear_points", lambda *, collection=None: 7)

    response = client.delete(f"/api/knowledge/bases/{BASE}/items")

    assert response.status_code == 200
    assert response.json() == {"deleted": 7}


def test_clear_items_on_empty_returns_zero(monkeypatch):
    monkeypatch.setattr(knowledge, "clear_points", lambda *, collection=None: 0)

    response = client.delete(f"/api/knowledge/bases/{BASE}/items")

    assert response.status_code == 200
    assert response.json() == {"deleted": 0}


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


def test_rename_base_returns_new_name_and_count(monkeypatch):
    calls = []
    monkeypatch.setattr(
        knowledge,
        "rename_collection",
        lambda old, new: calls.append((old, new)) or 5,
    )

    response = client.post(
        "/api/knowledge/bases/旧库/rename", json={"name": "  新库  "}
    )

    assert response.status_code == 200
    assert response.json() == {"name": "新库", "count": 5}
    assert calls == [("旧库", "新库")]


def test_rename_base_same_name_skips_migration(monkeypatch):
    def fail(_old, _new):
        raise AssertionError("同名不应迁移集合")

    monkeypatch.setattr(knowledge, "rename_collection", fail)
    monkeypatch.setattr(knowledge, "count_points", lambda *, collection: 3)

    response = client.post("/api/knowledge/bases/产品库/rename", json={"name": "产品库"})

    assert response.status_code == 200
    assert response.json() == {"name": "产品库", "count": 3}


def test_rename_base_conflict_returns_409(monkeypatch):
    def fail(_old, _new):
        raise ValueError("知识库已存在")

    monkeypatch.setattr(knowledge, "rename_collection", fail)

    response = client.post("/api/knowledge/bases/产品库/rename", json={"name": "已有库"})

    assert response.status_code == 409
    assert response.json()["detail"] == "知识库已存在"


def test_rename_base_missing_returns_404(monkeypatch):
    monkeypatch.setattr(knowledge, "collection_exists", lambda name: False)

    response = client.post("/api/knowledge/bases/nope/rename", json={"name": "新库"})

    assert response.status_code == 404
    assert response.json()["detail"] == "知识库不存在"


def test_rename_base_rejects_bad_name():
    bad_names = ["", "x" * (knowledge_schema.MAX_BASE_NAME_LEN + 1), "a/b"]
    for name in bad_names:
        response = client.post(
            "/api/knowledge/bases/产品库/rename", json={"name": name}
        )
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
