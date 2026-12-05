import logging
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from ..rag.chunker import split_text
from ..rag.parsers import SUPPORTED_SUFFIXES, parse_bytes
from ..schema.knowledge import (
    MAX_SPLIT_TEXT,
    SplitRequest,
    SplitResult,
    UploadResult,
)

logger = logging.getLogger(__name__)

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
