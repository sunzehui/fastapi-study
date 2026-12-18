import contextlib
import os
import tempfile
import threading
from pathlib import Path

SUPPORTED_SUFFIXES = {".txt", ".md", ".markdown", ".pdf", ".docx", ".epub"}

_CONVERTER = None
_CONVERTER_LOCK = threading.Lock()


def _get_converter():
    """懒加载 Docling DocumentConverter，供 md/pdf/docx/epub 解析复用。

    PDF 流水线在 macOS 上自动选择 MPS 会触发 torch 崩溃，默认走 CPU；
    需要 GPU 时可通过环境变量 DOCLING_DEVICE 覆盖（如 cuda）。
    """
    global _CONVERTER
    if _CONVERTER is None:
        with _CONVERTER_LOCK:
            if _CONVERTER is None:
                from docling.datamodel.accelerator_options import (
                    AcceleratorDevice,
                    AcceleratorOptions,
                )
                from docling.datamodel.base_models import InputFormat
                from docling.datamodel.pipeline_options import PdfPipelineOptions
                from docling.document_converter import (
                    DocumentConverter,
                    PdfFormatOption,
                )

                device = os.getenv("DOCLING_DEVICE", "cpu")
                if device == "cpu":
                    device = AcceleratorDevice.CPU
                pdf_options = PdfPipelineOptions(
                    accelerator_options=AcceleratorOptions(device=device)
                )
                _CONVERTER = DocumentConverter(
                    format_options={
                        InputFormat.PDF: PdfFormatOption(
                            pipeline_options=pdf_options
                        )
                    }
                )
    return _CONVERTER


def normalize_filename(filename: str) -> str:
    """`.epub.zip` 实际是 EPUB 被套了 zip 后缀，上传时去掉多余的 `.zip`。"""
    if filename.lower().endswith(".epub.zip"):
        return filename[: -len(".zip")]
    return filename


def parse_document(path: str | Path) -> str:
    """把支持的文件解析成 Markdown 文本。

    txt 直接按 UTF-8 读取；md/markdown/pdf/docx/epub 交给 Docling 转换，
    表格、标题、列表等结构以 Markdown 形式保留。
    """
    file = Path(path)
    suffix = file.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(f"不支持的文件类型：{suffix or '(无后缀)'}")
    if suffix == ".txt":
        return file.read_text(encoding="utf-8")

    from docling.datamodel.base_models import ConversionStatus

    result = _get_converter().convert(str(file))
    if result.status != ConversionStatus.SUCCESS:
        raise ValueError(f"解析失败：{result.status.value}")
    return result.document.export_to_markdown()


def parse_bytes(filename: str, data: bytes) -> str:
    """把上传的 bytes 落到同后缀临时文件后复用 parse_document。"""
    filename = normalize_filename(filename)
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
