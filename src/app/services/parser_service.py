"""
Parser Service
==============
Trích xuất text từ tài liệu PDF/DOCX (text-based) và ảnh/PDF scan (qua OCR).

Contract:
  - ``parse_pdf`` / ``parse_docx`` / ``parse_image`` / ``parse_file`` trả về
    ``list[str]``: mỗi phần tử là một block text đã chuẩn hóa NFC — PDF là text từng
    trang, DOCX là từng paragraph / cell bảng không rỗng, ảnh là text OCR.
  - **PDF không có text layer** (bản scan): nếu ``settings.ocr_enabled`` → fallback OCR
    qua ``ocr_service``; nếu tắt hoặc OCR không ra text → ghi ``warning`` log và trả
    ``[]`` (KHÔNG raise) để job tiếp tục xử lý file kế tiếp.
  - **File rỗng**: ghi ``warning`` log và trả ``[]`` (KHÔNG raise).
  - **File corrupt / không đọc được**: ghi ``warning`` log và raise ``ParserError`` để
    tầng trên (``FolderReader``) skip file đó và ghi vào danh sách lỗi.
  - Đuôi file không hỗ trợ → ``UnsupportedFormatError``.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.core.config import settings

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tiff", ".bmp"}
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".csv"} | IMAGE_EXTENSIONS


class ParserError(Exception):
    """Lỗi đọc/parse tài liệu (vd file corrupt)."""


class UnsupportedFormatError(ParserError):
    """Đuôi file không được module hỗ trợ."""


def _normalize(text: str) -> str:
    """Chuẩn hóa Unicode về dạng NFC và strip khoảng trắng thừa."""
    return unicodedata.normalize("NFC", text).strip()


def parse_pdf(path: str | Path) -> list[str]:
    """
    Trích text từ PDF text-based bằng pypdf.

    Returns
    -------
    list[str]: mỗi phần tử là text của một trang (đã NFC-normalize), bỏ trang rỗng.
    Trả ``[]`` nếu không trích được text nào (có thể là bản scan → cần OCR).

    Raises
    ------
    ParserError: File hỏng / không đọc được (PdfReadError).
    """
    path = Path(path)
    try:
        reader = PdfReader(str(path))
        pages = [_normalize(page.extract_text() or "") for page in reader.pages]
    except PdfReadError as exc:
        logger.warning("PdfReadError khi đọc '%s': %s → skip", path.name, exc)
        raise ParserError(f"Không đọc được PDF '{path.name}': {exc}") from exc

    blocks = [p for p in pages if p]
    words = " ".join(blocks).split()
    is_garbled = (
        bool(words)
        and (sum(1 for w in words if re.search(r"[a-zA-Z]\d|\d[a-zA-Z]", w)) / len(words))
        > 0.08
    )
    if not blocks or (is_garbled and settings.ocr_enabled):
        if settings.ocr_enabled:
            # Không có text layer hoặc text bị rác font/OCR sai -> fallback OCR
            from app.services import ocr_service

            logger.info(
                "'%s' không có text layer hoặc bị lỗi font/rác chữ → thử OCR",
                path.name,
            )
            return ocr_service.ocr_pdf(path)
        logger.warning(
            "'%s' không trích được text (rỗng/bản scan), OCR đang tắt → trả []",
            path.name,
        )
        return []
    return blocks


def parse_image(path: str | Path) -> list[str]:
    """
    Trích text từ file ảnh bằng OCR (qua ``ocr_service``).

    Returns
    -------
    list[str]: ``[text]`` nếu OCR ra text; ``[]`` nếu ảnh không có text.

    Raises
    ------
    OCRError (ParserError): Thiếu binary OCR hoặc không đọc được ảnh.
    """
    from app.services import ocr_service

    text = ocr_service.ocr_image(path)
    return [text] if text else []


def parse_docx(path: str | Path) -> list[str]:
    """
    Trích text từ DOCX bằng python-docx.

    Flatten heading/bullet/paragraph và cả text trong bảng thành các block text phẳng.

    Returns
    -------
    list[str]: mỗi phần tử là một paragraph / cell bảng không rỗng (đã NFC-normalize).
    Trả ``[]`` nếu file không có text.

    Raises
    ------
    ParserError: File hỏng / không mở được.
    """
    path = Path(path)
    try:
        doc = DocxDocument(str(path))
    except Exception as exc:  # python-docx ném nhiều loại lỗi khi file hỏng
        logger.warning("Không mở được DOCX '%s': %s → skip", path.name, exc)
        raise ParserError(f"Không đọc được DOCX '{path.name}': {exc}") from exc

    blocks: list[str] = []
    for para in doc.paragraphs:
        text = _normalize(para.text)
        if text:
            blocks.append(text)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                text = _normalize(cell.text)
                if text:
                    blocks.append(text)

    if not blocks:
        logger.warning("'%s' không chứa text → trả []", path.name)
        return []
    return blocks


def parse_csv(path: str | Path) -> list[str]:
    """
    Trích text từ CSV bằng csv.reader.

    Returns
    -------
    list[str]: Mỗi phần tử là một dòng trong CSV (các cột ngăn cách bởi dấu phẩy).
    """
    import csv

    path = Path(path)
    blocks: list[str] = []
    try:
        with open(path, encoding="utf-8-sig") as f:
            reader = csv.reader(f)
            for row in reader:
                # Bỏ qua dòng rỗng hoặc chỉ có khoảng trắng
                non_empty = [cell.strip() for cell in row if cell.strip()]
                if non_empty:
                    blocks.append(", ".join(non_empty))
    except Exception as exc:
        logger.warning("Không đọc được CSV '%s': %s → skip", path.name, exc)
        raise ParserError(f"Không đọc được CSV '{path.name}': {exc}") from exc

    if not blocks:
        logger.warning("'%s' không chứa text → trả []", path.name)
        return []
    return blocks


def parse_file(path: str | Path) -> list[str]:
    """
    Chọn parser theo đuôi file và trả về ``list[str]``.

    Raises
    ------
    UnsupportedFormatError: Đuôi file không nằm trong ``SUPPORTED_EXTENSIONS``.
    ParserError: Xem ``parse_pdf`` / ``parse_docx``.
    """
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return parse_pdf(path)
    if suffix == ".docx":
        return parse_docx(path)
    if suffix == ".csv":
        return parse_csv(path)
    if suffix in IMAGE_EXTENSIONS:
        return parse_image(path)
    raise UnsupportedFormatError(
        f"Định dạng '{suffix}' không được hỗ trợ (chỉ .pdf, .docx, .csv, ảnh)."
    )
