import tempfile
from pathlib import Path

import pytest
from docx import Document
from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct

from app.rag.chunker import split_text
from app.rag.embedding import EMBED_DIM
from app.rag.parsers import parse_bytes, parse_document
from app.rag.store import ensure_collection, search, upsert


def _unit(index: int) -> list[float]:
    vector = [0.0] * EMBED_DIM
    vector[index] = 1.0
    return vector


def test_parse_txt_and_markdown(tmp_path):
    txt = tmp_path / "a.txt"
    txt.write_text("你好\nworld", encoding="utf-8")
    md = tmp_path / "b.md"
    md.write_text("# 标题\n正文", encoding="utf-8")

    assert parse_document(txt) == "你好\nworld"
    assert parse_document(md) == "# 标题\n正文"


def test_parse_docx(tmp_path):
    path = tmp_path / "a.docx"
    document = Document()
    document.add_paragraph("第一段")
    document.add_paragraph("第二段")
    document.save(path)

    assert parse_document(path) == "第一段\n\n第二段"


def test_parse_unsupported_suffix(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("x", encoding="utf-8")

    with pytest.raises(ValueError):
        parse_document(path)


def test_split_text_uses_window_and_overlap():
    chunks = split_text("0123456789", size=4, overlap=1)

    assert chunks == ["0123", "3456", "6789"]
    assert all(chunks[i][-1] == chunks[i + 1][0] for i in range(len(chunks) - 1))


def test_split_text_without_overlap():
    assert split_text("abcdef", size=3, overlap=0) == ["abc", "def"]


def test_split_text_fixed_keeps_repetitive_tail_window():
    assert split_text("aaaaaa", size=4, overlap=2) == ["aaaa", "aaaa"]


def test_split_text_hard_split_keeps_repetitive_unit_tail():
    assert split_text("aaaaaaaa\nxx", size=4, overlap=2, mode="line") == [
        "aaaa",
        "aaaa",
        "aaaa",
        "xx",
    ]


def test_split_text_overlap_skipped_when_it_would_exceed_size():
    assert split_text("aaaa\nbbbb\ncccc", size=6, overlap=4, mode="line") == [
        "aaaa",
        "bbbb",
        "cccc",
    ]


def test_split_text_carries_back_multiple_whole_units():
    assert split_text("a\nb\nc\nd\ne", size=5, overlap=3, mode="line") == [
        "a\nb\nc",
        "b\nc\nd",
        "c\nd\ne",
    ]


def test_split_text_rejects_bad_params():
    with pytest.raises(ValueError):
        split_text("abc", size=0, overlap=0)
    with pytest.raises(ValueError):
        split_text("abc", size=4, overlap=4)
    with pytest.raises(ValueError):
        split_text("abc", size=4, overlap=-1)


def test_split_text_blank_returns_empty():
    assert split_text("   \n ", size=4, overlap=1) == []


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


def test_split_text_fixed_allows_overlap_over_half_size():
    assert split_text("abcdefgh", size=6, overlap=5) == [
        "abcdef",
        "bcdefg",
        "cdefgh",
    ]


def test_split_text_separator_mode_drops_whitespace_only_chunks():
    assert split_text("abc   \nxy", size=3, overlap=0, mode="line") == ["abc", "xy"]


def test_split_text_hard_split_starts_fresh_chunk():
    assert split_text("aaaaaaaaaaaa\nxy", size=6, overlap=4, mode="line") == [
        "aaaaaa",
        "aaaaaa",
        "aaaaaa",
        "aaaaaa",
        "xy",
    ]


def test_qdrant_local_roundtrip(tmp_path):
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    try:
        ensure_collection(client)
        upsert(
            [
                PointStruct(id=1, vector=_unit(0), payload={"text": "甲"}),
                PointStruct(id=2, vector=_unit(1), payload={"text": "乙"}),
            ],
            client=client,
        )

        hits = search(_unit(0), client=client, limit=2)

        assert [hit.id for hit in hits] == [1, 2]
        assert hits[0].payload["text"] == "甲"
        assert hits[0].score == pytest.approx(1.0)
    finally:
        client.close()


def test_parse_bytes_txt():
    data = "第一行\n第二行".encode("utf-8")

    assert parse_bytes("note.txt", data) == "第一行\n第二行"
    assert parse_bytes("NOTE.TXT", data) == "第一行\n第二行"


def test_parse_bytes_rejects_unsupported_suffix():
    with pytest.raises(ValueError):
        parse_bytes("note.csv", b"a,b")


def test_parse_docx_skips_empty_paragraphs(tmp_path):
    path = tmp_path / "b.docx"
    document = Document()
    document.add_paragraph("第一段")
    document.add_paragraph("   ")
    document.add_paragraph("第二段")
    document.save(path)

    assert parse_document(path) == "第一段\n\n第二段"


def test_parse_bytes_unsupported_suffix_creates_no_temp_file(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    with pytest.raises(ValueError):
        parse_bytes("note.csv", b"x")

    assert list(tmp_path.iterdir()) == []


def test_parse_bytes_removes_temp_file_when_write_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    with pytest.raises(TypeError):
        parse_bytes("note.txt", "not bytes")

    assert list(tmp_path.iterdir()) == []


def test_parse_bytes_removes_temp_file_when_parsing_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    def boom(path):
        assert Path(path).exists()
        raise RuntimeError("boom")

    monkeypatch.setattr("app.rag.parsers.parse_document", boom)

    with pytest.raises(RuntimeError):
        parse_bytes("note.txt", b"data")

    assert list(tmp_path.iterdir()) == []


def test_split_text_stops_at_max_chunks_for_fixed():
    with pytest.raises(ValueError, match="块数"):
        split_text("abcdef", size=1, overlap=0, max_chunks=3)


def test_split_text_stops_at_max_chunks_for_hard_split():
    with pytest.raises(ValueError, match="块数"):
        split_text("abcdef\nxx", size=1, overlap=0, mode="line", max_chunks=3)


def test_split_text_counts_merged_chunks_against_limit():
    with pytest.raises(ValueError, match="块数超过 2"):
        split_text("aaa\nbbb\nccc", size=3, overlap=0, mode="line", max_chunks=2)

    assert len(split_text("aaa\nbbb\nccc", size=3, overlap=0, mode="line", max_chunks=3)) == 3


def test_hard_split_reports_global_limit():
    with pytest.raises(ValueError, match="块数超过 2"):
        split_text("ab\nghijkl", size=2, overlap=0, mode="line", max_chunks=2)


def test_separator_mode_ignores_blank_windows_for_limit():
    assert split_text("   abc", size=1, overlap=0, mode="line", max_chunks=4) == [
        "a",
        "b",
        "c",
    ]
    assert split_text("abc   ", size=1, overlap=0, mode="line", max_chunks=3) == [
        "a",
        "b",
        "c",
    ]
    with pytest.raises(ValueError, match="块数超过 2"):
        split_text("   abc", size=1, overlap=0, mode="line", max_chunks=2)


def test_separator_mode_allows_long_whitespace_tail():
    text = "x" * 100 + " " * 1_000_050

    chunks = split_text(text, size=100, overlap=0, mode="line", max_chunks=10000)

    assert chunks == ["x" * 100]


def test_separator_mode_rejects_expensive_windows():
    with pytest.raises(ValueError, match="代价"):
        split_text(
            "x" + " " * 99_999, size=8000, overlap=7999, mode="line", max_chunks=10000
        )
