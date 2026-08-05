"""
Heading Service
===============
Module chuyên biệt xử lý nhận diện và chuẩn hóa tiêu đề (heading) trong văn bản
theo cấu hình từ khóa động từ file JSON (header_keywords.json), giúp dễ dàng
thêm / xóa / tùy chỉnh quy tắc tiêu đề mà không cần can thiệp vào code chunking.

VAI TRÒ — FALLBACK, không phải nguồn tiêu đề chính:
  Khi tài liệu ghi sẵn cấu trúc thật, ``parser_service`` đã gắn ``#`` trực tiếp
  trước khi văn bản tới đây:
    - DOCX: đọc style Word (``Heading 1``..``Heading 6``, ``Title``).
    - PDF: đọc cây bookmark, hoặc quét cỡ chữ toàn tài liệu qua ``pymupdf4llm``.
  ``chunking_service.split()`` chỉ gọi ``normalize_markdown_headers()`` ở đây khi
  văn bản đầu vào KHÔNG có sẵn dấu ``#`` nào — tức nhánh OCR (ảnh/PDF scan), CSV,
  hoặc text nhập tay không có cấu trúc. Regex từ khóa tiếng Việt là lựa chọn hợp
  lý duy nhất cho các nhánh đó vì không còn metadata cấu trúc nào để đọc lại.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

UPPER_VN_PATTERN = (
    r"[A-ZÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚÝĂĐĨŨƠƯẠẢẤẦẨẪẬẮẰẲẴẶẸẺẼẾỀỂỄỆỈỊỌỎỐỒỔỖỘỚỜỞỠỢỤỦỨỪỬỮỰỲỴỶỸ]"
)

# Cấu hình mặc định phòng trường hợp không tìm thấy hoặc lỗi file header_keywords.json
DEFAULT_HEADING_CONFIG: dict[str, Any] = {
    "glued_prefixes": [
        "Chương",
        "Bài",
        "Phần",
        "Mục",
        "Điều",
        "Khoản",
        "Câu",
        "Phụ lục",
        "Tài liệu",
        "Kết luận",
        "Tổng quan",
    ],
    "level1_keywords": [
        "Bài tập lớn",
        "Tài liệu tham khảo",
        "Kết luận",
        "Mục lục",
        "Lời nói đầu",
        "Lời mở đầu",
        "Tổng quan",
        "Phụ lục",
    ],
    "level1_numbered_keywords": [
        "Chương",
        "Phần",
    ],
    "level1_prefixes": [
        "Kính gửi",
        "Danh sách",
        "Thông báo",
        "Quyết định",
        "Báo cáo",
        "Thư mời",
        "Biên bản",
        "Hợp đồng",
    ],
    "custom_patterns": [],
    "enable_roman_numerals": True,
    "enable_numbered_headings": True,
    "enable_letter_headings": True,
    "max_length_glued": 80,
    "max_length_header": 100,
}


def _resolve_config_path() -> Path | None:
    """
    Tìm đường dẫn tới file header_keywords.json theo thứ tự ưu tiên:
    1. Từ biến môi trường HEADER_KEYWORDS_PATH
    2. Thư mục hiện tại (Path.cwd())
    3. Thư mục gốc của dự án (project root)
    """
    env_path = os.getenv("HEADER_KEYWORDS_PATH", "header_keywords.json")
    candidates = [
        Path(env_path),
        Path.cwd() / env_path,
        Path(__file__).resolve().parents[3] / env_path,
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _build_glued_pattern(glued_prefixes: list[str]) -> str:
    if not glued_prefixes:
        return r"Chương|Bài|Phần|Mục|Điều|Khoản|Câu|Phụ\s+lục|Tài\s+liệu|Kết\s+luận|Tổng\s+quan"
    escaped = [re.escape(k).replace(r"\ ", r"\s+") for k in glued_prefixes]
    return "|".join(escaped)


def _build_level1_regex(config: dict[str, Any]) -> re.Pattern[str]:
    parts: list[str] = []

    # 1. Từ khóa có số đi kèm (ví dụ: "Chương 1", "Phần 2")
    for k in config.get("level1_numbered_keywords", []):
        pattern = re.escape(k).replace(r"\ ", r"\s+") + r"\s+\d+"
        parts.append(pattern)

    # 2. Từ khóa cố định / cụm từ đầy đủ (ví dụ: "Bài tập lớn", "Kết luận", "Mục lục")
    for k in config.get("level1_keywords", []):
        pattern = re.escape(k).replace(r"\ ", r"\s+")
        parts.append(pattern)

    # 3. Từ khóa bắt đầu dòng (ví dụ: "Kính gửi", "Danh sách", "Thông báo")
    for k in config.get("level1_prefixes", []):
        escaped = re.escape(k).replace(r"\ ", r"\s+")
        if k.strip().lower() == "kính gửi":
            pattern = rf"{escaped}:?.*"
        else:
            pattern = rf"{escaped}(?::|\s+|$).*"
        parts.append(pattern)

    # 4. Custom regex patterns (nếu có)
    for p in config.get("custom_patterns", []):
        if p and isinstance(p, str):
            parts.append(p)

    if not parts:
        default_p = (
            r"Chương\s+\d+|Bài\s+tập\s+lớn|Phần\s+\d+|Tài\s+liệu\s+tham\s+khảo|"
            r"Kết\s+luận|Mục\s+lục|Lời\s+nói\s+đầu|Lời\s+mở\s+đầu|Tổng\s+quan|Phụ\s+lục|"
            r"Kính\s+gửi:?.*|Danh\s+sách\s+.*|Thông\s+báo\s+.*|Quyết\s+định\s+.*|"
            r"Báo\s+cáo\s+.*|Thư\s+mời\s+.*|Biên\s+bản\s+.*|Hợp\s+đồng\s+.*"
        )
        return re.compile(rf"^({default_p})", re.IGNORECASE)

    combined = "|".join(parts)
    return re.compile(rf"^({combined})", re.IGNORECASE)


class HeadingService:
    """
    Dịch vụ quản lý cấu hình và thực hiện chuẩn hóa tiêu đề Markdown cho văn bản.
    Hỗ trợ đọc từ file cấu hình JSON và tự động cập nhật nếu file thay đổi.
    """

    def __init__(self, config_path: Path | str | None = None) -> None:
        self._custom_config_path = Path(config_path) if config_path else None
        self._config: dict[str, Any] = dict(DEFAULT_HEADING_CONFIG)
        self._config_file: Path | None = None
        self._last_mtime: float = 0.0
        self._last_check_time: float = 0.0

        # Các regex compiled
        self._glued_regex: re.Pattern[str] | None = None
        self._level1_regex: re.Pattern[str] | None = None
        self._roman_regex = re.compile(r"^(?:[IVXLCDM]+\.)\s+[A-ZÀ-Ỹ].*")
        self._numbered_regex = re.compile(r"^((?:\d+\.)+)(?:\d+)?\s+([A-ZÀ-Ỹ].*)")
        self._letter_regex = re.compile(r"^[a-z](?:\)|\.)\s+[A-ZÀ-Ỹ0-9].*")

        self._load_config(force=True)

    def _load_config(self, force: bool = False) -> None:
        now = time.time()
        if not force and (now - self._last_check_time < 2.0):
            return  # Tránh kiểm tra đĩa quá nhiều trong vòng lặp ngắn

        self._last_check_time = now
        path = self._custom_config_path or _resolve_config_path()

        if path and path.is_file():
            try:
                mtime = path.stat().st_mtime
                if force or self._config_file != path or mtime != self._last_mtime:
                    with open(path, encoding="utf-8") as f:
                        loaded = json.load(f)
                    # Gộp cấu hình từ JSON với cấu hình mặc định (đảm bảo đầy đủ khoá)
                    new_config = dict(DEFAULT_HEADING_CONFIG)
                    if isinstance(loaded, dict):
                        new_config.update(loaded)
                    self._config = new_config
                    self._config_file = path
                    self._last_mtime = mtime
                    self._compile_regexes()
                    logger.debug("Loaded heading keywords config from %s", path)
            except Exception as e:
                logger.warning(
                    "Không thể tải file cấu hình %s (%s). Sử dụng cấu hình mặc định/hiện tại.",
                    path,
                    e,
                )
                if self._glued_regex is None or self._level1_regex is None:
                    self._compile_regexes()
        else:
            if force or self._glued_regex is None or self._level1_regex is None:
                self._config = dict(DEFAULT_HEADING_CONFIG)
                self._config_file = None
                self._last_mtime = 0.0
                self._compile_regexes()

    def _compile_regexes(self) -> None:
        glued_pattern = _build_glued_pattern(self._config.get("glued_prefixes", []))
        self._glued_regex = re.compile(
            rf"^((?:(?:[IVXLCDM]+\.|\d+(?:\.\d+)*\.?|[a-z][\)\.])\s+|(?:(?i:{glued_pattern}))(?:\s+[\w\d]+)?\s+)(?:[^.:!?\n]{{1,70}}?[.:](?=\s+{UPPER_VN_PATTERN})|(?:\S+\s+){{1,8}}?(?:\d+|[A-Za-zÀ-Ỹà-ỹ0-9]+)))\s+({UPPER_VN_PATTERN}.{{10,}})"
        )
        self._level1_regex = _build_level1_regex(self._config)

    def reload(self) -> dict[str, Any]:
        """Ép tải lại cấu hình từ file JSON (hoặc reset về mặc định nếu không có file)."""
        self._load_config(force=True)
        return dict(self._config)

    def get_config(self) -> dict[str, Any]:
        """Trả về cấu hình từ khóa hiện tại đang áp dụng."""
        self._load_config(force=False)
        return dict(self._config)

    def normalize_markdown_headers(self, text: str) -> str:
        """
        Chuẩn hóa các dòng tiêu đề theo cấp độ phân cấp động từ đa dạng nguồn tài liệu:
        - Cấp 1 (#): các từ khóa cấu trúc lớn, số La Mã ("I. ", "II. "), từ khóa theo cấu hình
        - Cấp 2 (##): số 2 cấp "1.1. ", "2.2. ", hoặc chữ cái "a) ", "b) "
        - Cấp 3 (###): số 3 cấp "1.1.1. ", "2.2.1. "
        - Cấp 4 (####): số 4 cấp trở lên "1.1.1.1. ", "2.2.1.1. "
        """
        if not text:
            return text
        self._load_config(force=False)

        lines = text.splitlines()
        out_lines: list[str] = []

        max_len_glued = int(self._config.get("max_length_glued", 80))
        max_len_header = int(self._config.get("max_length_header", 100))
        enable_roman = bool(self._config.get("enable_roman_numerals", True))
        enable_numbered = bool(self._config.get("enable_numbered_headings", True))
        enable_letter = bool(self._config.get("enable_letter_headings", True))

        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                out_lines.append(line)
                continue

            # 0. Tách tiêu đề dính liền với đoạn văn trên cùng 1 dòng
            if self._glued_regex:
                m_split = self._glued_regex.match(stripped)
                if m_split:
                    h_part, r_part = m_split.group(1).strip(), m_split.group(2).strip()
                    if len(h_part) <= max_len_glued:
                        out_lines.append(f"# {h_part}")
                        if r_part:
                            out_lines.append(r_part)
                        continue

            # 1. Từ khóa cấu trúc lớn -> Cấp 1 (#)
            if (
                self._level1_regex
                and self._level1_regex.match(stripped)
                and len(stripped) <= max_len_header
            ):
                out_lines.append(f"# {stripped}")
                continue

            # 2. Số La Mã: "I. ", "II. ", ... -> Cấp 1 (#)
            if (
                enable_roman
                and self._roman_regex.match(stripped)
                and len(stripped) <= max_len_header
            ):
                out_lines.append(f"# {stripped}")
                continue

            # 3. Tiêu đề số phân cấp (ví dụ: "1. ", "2.1. ", "2.2.1. ")
            if enable_numbered:
                m_num = self._numbered_regex.match(stripped)
                if m_num and len(stripped) <= max_len_header:
                    prefix = m_num.group(1)
                    dot_count = prefix.count(".")
                    level = min(max(dot_count, 1), 4)
                    out_lines.append(f"{'#' * level} {stripped}")
                    continue

            # 4. Tiêu đề dạng chữ cái "a) ", "b) ", "c) " hoặc "a. ", "b. " -> Cấp 2 (##)
            if (
                enable_letter
                and self._letter_regex.match(stripped)
                and len(stripped) <= max_len_header
            ):
                out_lines.append(f"## {stripped}")
                continue

            out_lines.append(line)

        return "\n".join(out_lines)


# Singleton instance mặc định của module
_default_service = HeadingService()


def normalize_markdown_headers(text: str) -> str:
    """
    Hàm tiện ích gọi chuẩn hóa tiêu đề bằng dịch vụ mặc định.
    """
    return _default_service.normalize_markdown_headers(text)


def reload_heading_config() -> dict[str, Any]:
    """
    Tải lại cấu hình từ khóa từ file header_keywords.json cho dịch vụ mặc định.
    """
    return _default_service.reload()


def get_heading_config() -> dict[str, Any]:
    """
    Lấy cấu hình hiện tại của dịch vụ mặc định.
    """
    return _default_service.get_config()


__all__ = [
    "HeadingService",
    "normalize_markdown_headers",
    "reload_heading_config",
    "get_heading_config",
    "DEFAULT_HEADING_CONFIG",
]
