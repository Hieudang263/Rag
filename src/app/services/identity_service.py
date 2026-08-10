"""
Identity Service
================
Tính "danh tính" (identity) của file dựa trên nội dung (sha256) và metadata
(tên file gốc, kích thước, thời gian sửa đổi cuối). Dùng để phát hiện các
file trùng nội dung dù khác tên trước khi lưu payload vào Qdrant.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

_HASH_CHUNK_SIZE = 8192  # 8KB - đọc theo chunk để tránh OOM với file lớn


def compute_file_identity(path: str | Path) -> dict:
    """
    Tính content_hash (sha256) và metadata nhận dạng của một file.

    Parameters
    ----------
    path : Đường dẫn tới file cần tính identity.

    Returns
    -------
    dict với các khóa:
        content_hash (str): sha256 hex digest của toàn bộ nội dung file.
            Hai file khác tên nhưng cùng nội dung sẽ cho cùng content_hash.
        original_filename (str): tên file gốc (basename, giữ nguyên đuôi).
        file_size_bytes (int): kích thước file tính bằng byte.
        last_modified (str): thời điểm sửa đổi cuối, định dạng ISO8601 (UTC).
    """
    file_path = Path(path)
    stat = file_path.stat()

    sha256 = hashlib.sha256()
    with file_path.open("rb") as f:
        while chunk := f.read(_HASH_CHUNK_SIZE):
            sha256.update(chunk)

    return {
        "content_hash": sha256.hexdigest(),
        "original_filename": file_path.name,
        "file_size_bytes": stat.st_size,
        "last_modified": datetime.fromtimestamp(
            stat.st_mtime, tz=timezone.utc
        ).isoformat(),
    }
