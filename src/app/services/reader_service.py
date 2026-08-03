"""
Reader Service
==============
Đọc file từ thư mục mount và trả về nội dung plain text.

Hỗ trợ:
  - TXT/MD: đọc text trực tiếp (UTF-8, chuẩn hóa NFC).
  - PDF/DOCX: trích text qua ``parser_service`` (text-based; PDF scan fallback OCR).
  - Ảnh (PNG/JPG/...): trích text qua ``parser_service`` bằng OCR.

Quy tắc:
  - File **rỗng** (không có text) → ghi ``warning`` log và **bỏ qua**, job tiếp tục
    file kế tiếp.
  - File **lỗi/parse fail** (``ParserError``) → ghi vào ``self.skipped`` để controller
    báo cho người dùng, không crash toàn luồng.
"""

from __future__ import annotations

import logging
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from app.services.identity_service import compute_file_identity
from app.services.parser_service import ParserError, parse_file

logger = logging.getLogger(__name__)

TEXT_EXTENSIONS = {".txt", ".md"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tiff", ".bmp"}
# PDF/DOCX/CSV + ảnh (OCR): đều trích text qua parser_service → parse_file.
PARSED_EXTENSIONS = {".pdf", ".docx", ".csv"} | IMAGE_EXTENSIONS
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | PARSED_EXTENSIONS


@dataclass
class DocumentFile:
    source: str  # đường dẫn tương đối so với folder gốc
    content: str  # plain text sẽ đưa vào chunk → embed
    identity: dict  # content_hash, original_filename, file_size_bytes, last_modified


class FolderReader:
    """Quét đệ quy thư mục và trả về danh sách file được hỗ trợ."""

    def __init__(self, folder: str) -> None:
        self.folder = Path(folder)
        # Danh sách file bị bỏ qua do lỗi parse: {"source", "error"}.
        self.skipped: list[dict] = []

    def read_all(self) -> list[DocumentFile]:
        docs: list[DocumentFile] = []
        self.skipped = []
        if not self.folder.exists():
            return docs
        for path in sorted(self.folder.rglob("*")):
            if not (path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS):
                continue
            if any(part.startswith(".") for part in path.relative_to(self.folder).parts):
                continue
            source = str(path.relative_to(self.folder))
            try:
                content = self._read_content(path, source)
                identity = compute_file_identity(path)
            except (ParserError, OSError, UnicodeDecodeError) as exc:
                self.skipped.append({"source": source, "error": str(exc)})
                continue
            if content:
                docs.append(
                    DocumentFile(source=source, content=content, identity=identity)
                )
        return docs

    def list_sources(self) -> list[str]:
        """Liệt kê đường dẫn TƯƠNG ĐỐI của mọi file được hỗ trợ (KHÔNG đọc nội dung).

        Dùng cho POST /ingest/run: enumerate nhẹ để phát per-file event, giữ RAM
        bounded (worker mới là bên đọc nội dung từng file)."""
        if not self.folder.exists():
            return []
        sources: list[str] = []
        for path in sorted(self.folder.rglob("*")):
            if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
                sources.append(str(path.relative_to(self.folder)))
        return sources

    def read_one(self, path: Path) -> DocumentFile | None:
        """Đọc ĐÚNG 1 file (dùng cho streaming per-file). Trả ``None`` nếu file rỗng /
        không hỗ trợ. Raise ``ParserError``/``OSError`` nếu corrupt để caller đẩy DLQ.

        ``source`` được tính TƯƠNG ĐỐI so với ``self.folder`` để khớp khóa
        ``source_file`` đã dùng lúc index (find/delete_by_source)."""
        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            return None
        try:
            source = str(path.relative_to(self.folder))
        except ValueError:
            source = path.name
        content = self._read_content(path, source)
        identity = compute_file_identity(path)
        if not content:
            return None
        return DocumentFile(source=source, content=content, identity=identity)

    def _read_content(self, path: Path, source: str) -> str:
        """Trả plain text của 1 file; chuỗi rỗng nếu file không có nội dung."""
        if path.suffix.lower() in TEXT_EXTENSIONS:
            raw = path.read_text(encoding="utf-8")
            text = unicodedata.normalize("NFC", raw).strip()
            if not text:
                logger.warning("'%s' rỗng → bỏ qua", source)
            return text
        # PDF/DOCX: parse_file trả list[str]; rỗng đã được parser ghi warning.
        blocks = parse_file(path)
        return "\n".join(blocks)
