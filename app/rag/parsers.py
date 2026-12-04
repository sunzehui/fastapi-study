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
        return "\n".join(paragraph.text for paragraph in Document(str(file)).paragraphs)
    raise ValueError(f"不支持的文件类型：{suffix or '(无后缀)'}")
