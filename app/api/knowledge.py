import json
import logging
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from qdrant_client.models import PointStruct
from starlette.concurrency import run_in_threadpool

from ..rag.chunker import split_text
from ..rag.embedding import EMBED_DIM, embed_texts
from ..rag.parsers import SUPPORTED_SUFFIXES, normalize_filename, parse_bytes
from ..rag.pipeline import retrieve
from ..rag.store import (
    clear_points,
    collection_exists,
    count_points,
    create_collection,
    delete_points,
    drop_collection,
    list_collections,
    list_points,
    rename_collection,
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
    RenameBaseRequest,
    SearchRequest,
    SearchResult,
    SplitRequest,
    SplitResult,
    UploadResult,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_SPLIT_CHUNKS = 10000
EMBED_BATCH_SIZE = 16


@router.post("/upload", response_model=UploadResult)
async def upload(file: UploadFile = File(...)):
    name = normalize_filename(file.filename or "")
    suffix = Path(name).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise HTTPException(
            status_code=415, detail=f"不支持的文件类型：{suffix or '(无后缀)'}"
        )

    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"文件超过 {MAX_UPLOAD_BYTES // (1024 * 1024)}MB 上限",
        )

    try:
        text = await run_in_threadpool(parse_bytes, name, data)
    except Exception:
        logger.exception("解析上传文件失败：%s", name)
        raise HTTPException(
            status_code=400, detail="解析失败：文件内容无法解析"
        ) from None

    if len(text) > MAX_SPLIT_TEXT:
        raise HTTPException(
            status_code=413,
            detail=f"解析后文本超过 {MAX_SPLIT_TEXT:,} 字符上限",
        )

    return {"name": name, "chars": len(text), "text": text}


@router.post("/split", response_model=SplitResult)
def split(body: SplitRequest):
    try:
        chunks = split_text(
            body.text,
            size=body.size,
            overlap=body.overlap,
            mode=body.mode,
            max_chunks=MAX_SPLIT_CHUNKS,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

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


@router.post("/embed", response_model=EmbedTextsResult)
def embed(body: EmbedTextsRequest):
    if not body.chunks:
        return {"dim": EMBED_DIM, "count": 0, "chunks": []}

    try:
        vectors = embed_texts([chunk.text for chunk in body.chunks])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    return {
        "dim": len(vectors[0]),
        "count": len(vectors),
        "chunks": _build_points(body.source, body.chunks, vectors),
    }


def _build_points(
    source: str, chunks: list, vectors: list[list[float]]
) -> list[PointStruct]:
    return [
        PointStruct(
            id=chunk.index,
            vector=vector,
            payload={"source": source, "text": chunk.text},
        )
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]


def _embed_event(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False) + "\n"


@router.post("/embed/stream")
async def embed_stream(body: EmbedTextsRequest):
    async def events():
        chunks = body.chunks
        total = len(chunks)
        if total == 0:
            yield _embed_event(
                {"type": "done", "dim": EMBED_DIM, "count": 0, "chunks": []}
            )
            return

        points: list[PointStruct] = []
        dim = EMBED_DIM
        for start in range(0, total, EMBED_BATCH_SIZE):
            batch = chunks[start : start + EMBED_BATCH_SIZE]
            try:
                vectors = await run_in_threadpool(
                    embed_texts, [chunk.text for chunk in batch]
                )
            except ValueError as exc:
                yield _embed_event({"type": "error", "detail": str(exc)})
                return
            except Exception:
                logger.exception("向量化失败：%s", body.source)
                yield _embed_event({"type": "error", "detail": "向量化失败"})
                return
            if vectors:
                dim = len(vectors[0])
            points.extend(_build_points(body.source, batch, vectors))
            yield _embed_event(
                {"type": "progress", "done": len(points), "total": total}
            )

        yield _embed_event(
            {
                "type": "done",
                "dim": dim,
                "count": len(points),
                "chunks": [point.model_dump() for point in points],
            }
        )

    return StreamingResponse(
        events(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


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


@router.post("/bases/{name}/rename", response_model=BaseInfo)
def rename_base(name: str, body: RenameBaseRequest):
    _require_collection(name)
    if body.name == name:
        return {"name": name, "count": count_points(collection=name)}
    try:
        count = rename_collection(name, body.name)
    except ValueError as exc:
        message = str(exc)
        status = 404 if message == "知识库不存在" else 409
        raise HTTPException(status_code=status, detail=message) from None
    return {"name": body.name, "count": count}


@router.delete("/bases/{name}", response_model=DeleteResult)
def delete_base(name: str):
    _require_collection(name)
    deleted = count_points(collection=name)
    drop_collection(name)
    return {"deleted": deleted}


@router.post("/bases/{name}/search", response_model=SearchResult, response_model_exclude_none=True)
def search(name: str, body: SearchRequest):
    _require_collection(name)
    try:
        options = body.model_dump(exclude={"question", "top_k"}, exclude_unset=True, exclude_none=True)
        hits = retrieve(body.question, top_k=body.top_k, collection=name, **options)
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
