import contextlib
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

    temp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    temp_path = Path(temp.name)
    try:
        with temp:
            temp.write(data)
        return parse_document(temp_path)
    finally:
        with contextlib.suppress(OSError):
            temp_path.unlink()
