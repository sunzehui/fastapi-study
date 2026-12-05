from fastapi.testclient import TestClient

from app.api import knowledge
from app.main import app
from app.schema import knowledge as knowledge_schema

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
