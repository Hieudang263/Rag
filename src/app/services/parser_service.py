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


_DOCX_HEADING_RE = re.compile(r"^heading([1-9])$")


def _docx_heading_level(para) -> int | None:
    """Trả cấp tiêu đề (1..6) đọc từ style paragraph; ``None`` nếu là text thường.

    Word ghi sẵn cấp tiêu đề vào XML (``w:pStyle``), nên đây là dữ liệu thật do chính
    công cụ soạn thảo tạo ra — không phải suy đoán từ nội dung như regex từ khóa.
    Kiểm tra cả ``style.name`` ("Heading 1") lẫn ``style.style_id`` ("Heading1") vì
    tùy bản Word / ngôn ngữ giao diện mà trường nào có giá trị.
    """
    try:
        style = para.style
    except Exception:  # noqa: BLE001 - style hỏng/thiếu trong file lỗi
        return None
    if style is None:
        return None
    for raw in (getattr(style, "name", ""), getattr(style, "style_id", "")):
        if not raw:
            continue
        key = str(raw).replace(" ", "").replace("-", "").lower()
        if key == "title":
            return 1
        matched = _DOCX_HEADING_RE.match(key)
        if matched:
            return min(int(matched.group(1)), 6)
    return None


def _pdf_outline_by_page(reader: PdfReader) -> dict[int, list[tuple[int, str]]]:
    """Đọc cây bookmark của PDF → ``{chỉ số trang: [(cấp, tiêu đề), ...]}``.

    PDF xuất từ Word/LaTeX gần như luôn kèm cây bookmark — đó là cấu trúc tiêu đề
    thật do công cụ tạo file ghi ra. Trả ``{}`` nếu PDF không có outline hoặc outline
    hỏng, để caller thoái lui về cách cũ.
    """
    result: dict[int, list[tuple[int, str]]] = {}

    def walk(items, level: int) -> None:
        for item in items:
            if isinstance(item, list):
                walk(item, level + 1)
                continue
            try:
                page_idx = reader.get_destination_page_number(item)
                title = _normalize(str(item.title))
            except Exception:  # noqa: BLE001 - bookmark trỏ đích không hợp lệ
                continue
            if title and page_idx is not None and page_idx >= 0:
                result.setdefault(page_idx, []).append((min(level, 6), title))

    try:
        walk(reader.outline, 1)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Không đọc được outline PDF: %s", exc)
        return {}
    return result


def _pymupdf4llm_pages(path: Path, expected_pages: int) -> list[str] | None:
    """Trích PDF thành Markdown theo từng trang bằng ``pymupdf4llm``.

    Dùng ``IdentifyHeaders`` — quét cỡ chữ toàn tài liệu để tự suy ra cấp tiêu đề
    (``#``..``####``) — thay vì đoán qua danh sách từ khóa. Cách này không phụ thuộc
    ngôn ngữ tài liệu (tiếng Việt/Anh/định dạng lạ đều chạy được như nhau).

    QUAN TRỌNG: ``pymupdf4llm`` kéo theo gói ``pymupdf-layout`` (model layout ML,
    dùng ONNX) và MẶC ĐỊNH bật model đó. Ta chủ động tắt bằng ``use_layout(False)``
    ngay sau khi import để chỉ dùng heuristic cỡ chữ nhẹ — không tải/chạy thêm model
    nào, đúng yêu cầu không tốn thêm tài nguyên.

    Trả ``None`` nếu thư viện không dùng được, file lỗi, hoặc kết quả không khớp số
    trang mong đợi — caller khi đó thoái lui về nhánh pypdf/outline sẵn có.
    """
    try:
        import pymupdf4llm

        pymupdf4llm.use_layout(False)
        page_dicts = pymupdf4llm.to_markdown(str(path), page_chunks=True)
    except (
        Exception
    ) as exc:  # noqa: BLE001 - thư viện lỗi/thiếu → thoái lui, không raise
        logger.debug(
            "pymupdf4llm không xử lý được '%s': %s → dùng pypdf", path.name, exc
        )
        return None

    if len(page_dicts) != expected_pages:
        logger.debug(
            "pymupdf4llm trả %d trang khác pypdf (%d trang) cho '%s' → dùng pypdf",
            len(page_dicts),
            expected_pages,
            path.name,
        )
        return None

    md_pages = [_normalize(d.get("text", "") or "") for d in page_dicts]
    md_pages = [p for p in md_pages if p]  # bỏ trang rỗng, khớp contract của pypdf
    if not md_pages:
        return None
    logger.info("'%s': dùng pymupdf4llm (cỡ chữ) để nhận diện tiêu đề PDF", path.name)
    return md_pages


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
        and (
            sum(1 for w in words if re.search(r"[a-zA-Z]\d|\d[a-zA-Z]", w)) / len(words)
        )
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

    # Tầng 1: PDF text-based hợp lệ (không scan, không rác) → tăng cường bằng
    # pymupdf4llm, quét cỡ chữ toàn tài liệu để tự nhận diện tiêu đề (không phụ
    # thuộc từ khóa ngôn ngữ, không cần model layout ML nặng — xem ghi chú trong
    # _pymupdf4llm_pages). Đây là nhánh chính cho việc gắn tiêu đề PDF.
    enhanced = _pymupdf4llm_pages(path, expected_pages=len(pages))
    if enhanced is not None:
        return enhanced

    # Tầng 0 (fallback): pymupdf4llm không dùng được → thử cây bookmark PDF, nếu có.
    outline = _pdf_outline_by_page(reader)
    if not outline:
        return blocks

    marked: list[str] = []
    for idx, page_text in enumerate(pages):
        if not page_text:
            continue
        heads = "".join(
            f"{'#' * level} {title}\n\n" for level, title in outline.get(idx, [])
        )
        marked.append(f"{heads}{page_text}" if heads else page_text)
    logger.info(
        "'%s': dùng cây bookmark PDF cho %d tiêu đề (bỏ qua regex)",
        path.name,
        sum(len(v) for v in outline.values()),
    )
    return marked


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

    Paragraph mang style ``Heading N`` / ``Title`` được phát ra kèm tiền tố Markdown
    (``#``..``######``) đọc thẳng từ XML của Word; các paragraph còn lại và text trong
    bảng giữ nguyên dạng phẳng.

    Returns
    -------
    list[str]: mỗi phần tử là một paragraph / cell bảng không rỗng (đã NFC-normalize),
    riêng tiêu đề có tiền tố ``#``. Trả ``[]`` nếu file không có text.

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
    heading_count = 0
    for para in doc.paragraphs:
        text = _normalize(para.text)
        if not text:
            continue
        # Tầng 0: cấp tiêu đề lấy thẳng từ style Word, không đoán từ nội dung.
        level = _docx_heading_level(para)
        if level:
            heading_count += 1
            blocks.append(f"{'#' * level} {text}")
        else:
            blocks.append(text)
    if heading_count:
        logger.info(
            "'%s': dùng style Word cho %d tiêu đề (bỏ qua regex)",
            path.name,
            heading_count,
        )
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
