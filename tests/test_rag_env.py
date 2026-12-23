import tempfile
import zipfile
from pathlib import Path

import pytest
from docx import Document
from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct, ScoredPoint

from app.core.config import config
from app.rag import pipeline
from app.rag.chunker import split_text
from app.rag.embedding import EMBED_DIM
from app.rag.parsers import normalize_filename, parse_bytes, parse_document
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
    rename_collection,
    search,
    upsert,
)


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
    assert parse_document(md) == "# 标题\n\n正文"


def test_parse_docx(tmp_path):
    path = tmp_path / "a.docx"
    document = Document()
    document.add_paragraph("第一段")
    document.add_paragraph("第二段")
    document.save(path)

    assert parse_document(path) == "第一段\n\n第二段"


def _write_epub(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as archive:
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
<manifest><item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/><item id="c2" href="ch2.xhtml" media-type="application/xhtml+xml"/></manifest>
<spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>""",
        )
        archive.writestr(
            "OEBPS/ch1.xhtml",
            """<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>一</title></head><body><h1>第一章</h1><p>内容一</p></body></html>""",
        )
        archive.writestr(
            "OEBPS/ch2.xhtml",
            """<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>二</title></head><body><h1>第二章</h1><p>内容二</p></body></html>""",
        )


def test_parse_epub(tmp_path):
    path = tmp_path / "book.epub"
    _write_epub(path)

    assert parse_document(path) == "# 第一章\n\n内容一\n\n# 第二章\n\n内容二"


def test_parse_bytes_accepts_epub_zip_name(tmp_path):
    path = tmp_path / "book.epub"
    _write_epub(path)

    assert parse_bytes("book.epub.zip", path.read_bytes()) == (
        "# 第一章\n\n内容一\n\n# 第二章\n\n内容二"
    )


def test_normalize_filename_for_epub_zip():
    assert normalize_filename("book.epub.zip") == "book.epub"
    assert normalize_filename("book.EPUB.ZIP") == "book.EPUB"
    assert normalize_filename("book.zip") == "book.zip"
    assert normalize_filename("book.pdf.zip") == "book.pdf.zip"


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


def _hit(index: int, score: float, payload: dict) -> ScoredPoint:
    return ScoredPoint(id=index, version=0, score=score, payload=payload)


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


def test_retrieve_maps_hits_with_payload_defaults(monkeypatch):
    calls = _patch_retrieve(
        monkeypatch,
        [
            _hit(1, 0.9, {"text": "甲", "source": "a.txt"}),
            _hit(2, 0.5, {"text": "乙"}),
        ],
    )

    assert pipeline.retrieve("问题", top_k=3) == [
        {"text": "甲", "source": "a.txt", "score": 0.9},
        {"text": "乙", "source": "", "score": 0.5},
    ]
    assert calls["ensured"] is True
    assert calls["question"] == "问题"
    assert calls["limit"] == 3


def test_retrieve_passes_none_top_k_for_store_default(monkeypatch):
    calls = _patch_retrieve(monkeypatch, [])

    assert pipeline.retrieve("问题") == []
    assert calls["limit"] is None


def test_retrieve_blank_question_returns_empty_without_model_or_store(monkeypatch):
    def fail(*_args, **_kwargs):
        raise AssertionError("空白问题不应访问模型或向量库")

    _patch_retrieve(monkeypatch, [])
    monkeypatch.setattr(pipeline, "ensure_collection", fail, raising=False)
    monkeypatch.setattr(pipeline, "embed_query", fail, raising=False)
    monkeypatch.setattr(pipeline, "search", fail, raising=False)

    assert pipeline.retrieve("  \n ") == []


def test_retrieve_forwards_collection(monkeypatch):
    calls = _patch_retrieve(monkeypatch, [])

    assert pipeline.retrieve("问题", collection="产品库") == []
    assert calls["ensure_collection"] == "产品库"
    assert calls["collection"] == "产品库"


def test_retrieve_rejects_non_positive_top_k(monkeypatch):
    calls = _patch_retrieve(monkeypatch, [])

    with pytest.raises(ValueError):
        pipeline.retrieve("问题", top_k=0)

    assert calls == {}


def _seed_list_points(client: QdrantClient, count: int) -> None:
    ensure_collection(client)
    upsert(
        [
            PointStruct(
                id=index,
                vector=_unit(index),
                payload={"source": "a.txt", "index": index, "text": f"块{index}"},
            )
            for index in range(count)
        ],
        client=client,
    )


def test_list_points_paginates_with_cursor(tmp_path):
    client = QdrantClient(path=str(tmp_path / "list"))
    try:
        _seed_list_points(client, 3)

        first, cursor = list_points(2, client=client)
        assert [point.payload["text"] for point in first] == ["块0", "块1"]
        assert cursor is not None

        second, next_cursor = list_points(5, offset=cursor, client=client)
        assert [point.payload["text"] for point in second] == ["块2"]
        assert next_cursor is None
    finally:
        client.close()


def test_count_points_returns_total(tmp_path):
    client = QdrantClient(path=str(tmp_path / "count"))
    try:
        _seed_list_points(client, 4)

        assert count_points(client=client) == 4
    finally:
        client.close()


def test_delete_points_removes_existing_and_reports_count(tmp_path):
    client = QdrantClient(path=str(tmp_path / "delete"))
    try:
        _seed_list_points(client, 3)

        assert delete_points([0, 2], client=client) == 2
        assert count_points(client=client) == 1
        remaining, _ = list_points(10, client=client)
        assert [point.payload["text"] for point in remaining] == ["块1"]
    finally:
        client.close()


def test_delete_points_ignores_missing_ids(tmp_path):
    client = QdrantClient(path=str(tmp_path / "delete-missing"))
    try:
        _seed_list_points(client, 2)

        assert delete_points([0, 99], client=client) == 1
        assert count_points(client=client) == 1
    finally:
        client.close()


def test_clear_points_removes_all_and_keeps_collection(tmp_path):
    client = QdrantClient(path=str(tmp_path / "clear"))
    try:
        _seed_list_points(client, 3)

        assert clear_points(client=client) == 3
        assert count_points(client=client) == 0
        assert client.collection_exists(config.rag_collection)
    finally:
        client.close()


def test_clear_points_on_empty_collection(tmp_path):
    client = QdrantClient(path=str(tmp_path / "clear-empty"))
    try:
        ensure_collection(client)

        assert clear_points(client=client) == 0
    finally:
        client.close()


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


def test_rename_collection_moves_points_and_preserves_data(tmp_path):
    client = QdrantClient(path=str(tmp_path / "bases-rename"))
    try:
        create_collection("alpha", client=client)
        first_id = "8f14e45f-ceea-467f-a62e-0b8f0e5f9a11"
        second_id = "8f14e45f-ceea-467f-a62e-0b8f0e5f9a12"
        points = [
            PointStruct(
                id=first_id, vector=_unit(0), payload={"text": "甲", "index": 0}
            ),
            PointStruct(
                id=second_id, vector=_unit(1), payload={"text": "乙", "index": 1}
            ),
        ]
        upsert(points, collection="alpha", client=client)

        assert rename_collection("alpha", "beta", client=client) == 2
        assert list_collections(client=client) == ["beta"]
        assert collection_exists("alpha", client=client) is False
        assert count_points(collection="beta", client=client) == 2
        records, next_offset = list_points(10, collection="beta", client=client)
        assert next_offset is None
        assert [record.id for record in records] == [first_id, second_id]
        assert [record.payload for record in records] == [
            {"text": "甲", "index": 0},
            {"text": "乙", "index": 1},
        ]
        data = client.retrieve(
            collection_name="beta",
            ids=[first_id, second_id],
            with_vectors=True,
        )
        vectors = {record.id: record.vector for record in data}
        assert vectors[first_id][""] == pytest.approx(_unit(0))
        assert vectors[second_id][""] == pytest.approx(_unit(1))
        assert vectors[first_id]["bm25"].indices
        assert vectors[second_id]["bm25"].indices
    finally:
        client.close()


def test_rename_collection_rejects_missing_source_and_existing_target(tmp_path):
    client = QdrantClient(path=str(tmp_path / "bases-rename-err"))
    try:
        create_collection("alpha", client=client)
        create_collection("beta", client=client)
        with pytest.raises(ValueError, match="已存在"):
            rename_collection("alpha", "beta", client=client)
        with pytest.raises(ValueError, match="不存在"):
            rename_collection("missing", "gamma", client=client)
        assert list_collections(client=client) == ["alpha", "beta"]
    finally:
        client.close()
