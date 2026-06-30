"""
Reader Service
==============
Đọc file TXT/MD từ thư mục mount và trả về nội dung cùng metadata.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

SUPPORTED_EXTENSIONS = {".txt", ".md"}


@dataclass
class DocumentFile:
    source: str  # đường dẫn tương đối so với folder gốc
    content: str


class FolderReader:
    """Quét đệ quy thư mục và trả về danh sách file được hỗ trợ."""

    def __init__(self, folder: str) -> None:
        self.folder = Path(folder)

    def read_all(self) -> list[DocumentFile]:
        docs: list[DocumentFile] = []
        if not self.folder.exists():
            return docs
        for path in sorted(self.folder.rglob("*")):
            if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
                try:
                    content = path.read_text(encoding="utf-8")
                    docs.append(
                        DocumentFile(
                            source=str(path.relative_to(self.folder)),
                            content=content,
                        )
                    )
                except Exception:
                    pass  # bỏ qua file không đọc được, không crash toàn bộ luồng
        return docs
