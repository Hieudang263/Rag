"""
Google Drive Sync Service
=========================
Đồng bộ đệ quy tài liệu từ Google Drive về thư mục local inbox
thông qua Rclone.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".txt",
    ".csv",
    ".md",
    ".png",
    ".jpg",
    ".jpeg",
    ".tiff",
    ".bmp",
}


class GoogleDriveSyncService:
    def __init__(self) -> None:
        pass

    def _get_local_files(self, directory: Path) -> set[Path]:
        """Lấy danh sách các file được hỗ trợ trong thư mục."""
        files = set()
        if not directory.exists():
            return files
        for path in directory.rglob("*"):
            if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
                files.add(path.resolve())
        return files

    def sync_folder(
        self, folder_id: str | None = None, target_dir: str | None = None
    ) -> dict[str, Any]:
        """
        Đồng bộ toàn bộ file từ Google Drive folder về target_dir bằng rclone.
        """
        target_folder_id = folder_id or settings.gdrive_folder_id
        if not target_folder_id:
            logger.error("GDRIVE_FOLDER_ID chưa được cấu hình.")
            return {
                "status": "error",
                "message": "Missing folder_id",
                "downloaded": 0,
            }

        destination_path = Path(target_dir or settings.ingest_folder) / "gdrive"
        if str(destination_path).startswith("/app") and not Path("/app").exists():
            project_root = Path(__file__).parent.parent.parent.parent
            destination_path = project_root / "data" / "inbox" / "gdrive"

        destination_path.mkdir(parents=True, exist_ok=True)

        logger.info(
            "Bắt đầu đồng bộ Google Drive Folder ID: %s bằng Rclone", target_folder_id
        )

        # Lấy danh sách file trước khi đồng bộ (dùng để detect file bị xóa)
        pre_sync_files = self._get_local_files(destination_path)

        # Chạy rclone
        # Lưu ý: Remote config trong rclone.conf cần được đặt tên là 'gdrive'
        cmd = [
            "rclone",
            "sync",
            "gdrive:",
            str(destination_path),
            "--drive-root-folder-id",
            target_folder_id,
            "--drive-export-formats",
            "pdf,csv,docx,xlsx",
            "-v",
        ]

        try:
            # Chạy rclone và chờ kết quả
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            logger.debug("Rclone output:\n%s", result.stderr)
        except subprocess.CalledProcessError as exc:
            logger.error("Lỗi khi chạy rclone: %s\nOutput: %s", exc, exc.stderr)
            return {
                "status": "error",
                "message": f"Rclone error: {exc.stderr}",
                "downloaded": 0,
                "skipped": 0,
                "deleted": 0,
                "failed": 1,
            }
        except FileNotFoundError:
            logger.error("Không tìm thấy lệnh rclone. Vui lòng cài đặt rclone.")
            return {
                "status": "error",
                "message": "rclone command not found",
                "downloaded": 0,
                "skipped": 0,
                "deleted": 0,
                "failed": 1,
            }

        # Lấy danh sách file sau khi đồng bộ
        post_sync_files = self._get_local_files(destination_path)

        # Tìm các file bị xóa bởi rclone (có trong pre_sync nhưng vắng trong post_sync)
        deleted_files = pre_sync_files - post_sync_files

        # Thực hiện gọi QdrantClient để xóa vector
        deleted_count = self._reconcile_deletions(deleted_files)

        # Đếm số lượng thay đổi cơ bản
        new_files_count = len(post_sync_files - pre_sync_files)
        skipped_count = len(post_sync_files.intersection(pre_sync_files))

        return {
            "status": "success",
            "folder_id": target_folder_id,
            "downloaded": new_files_count,
            "skipped": skipped_count,
            "deleted": deleted_count,
            "failed": 0,
        }

    def _reconcile_deletions(self, deleted_files: set[Path]) -> int:
        """
        Gọi lệnh purge vector trong Qdrant cho các file đã bị rclone xóa.
        """
        deleted_count = 0
        if not deleted_files:
            return 0

        # Nạp QdrantClient để xóa vector
        qdrant_client = None
        try:
            from app.clients.qdrant_client import QdrantClient

            qdrant_client = QdrantClient()
        except Exception as exc:
            logger.warning("Không thể nạp QdrantClient để xóa vector: %s", exc)

        for path in deleted_files:
            logger.info(
                "Phát hiện file đã bị xóa trên Google Drive: %s. "
                "Tiến hành purge vector Qdrant...",
                path,
            )
            # Purge vector points trong Qdrant DB
            if qdrant_client:
                try:
                    qdrant_client.delete_by_source(str(path))
                    logger.info("Đã xóa vector của file '%s' trong Qdrant.", path)
                except Exception as exc:
                    logger.warning(
                        "Không thể xóa vector của file '%s' trong Qdrant: %s",
                        path,
                        exc,
                    )
            deleted_count += 1

        return deleted_count
