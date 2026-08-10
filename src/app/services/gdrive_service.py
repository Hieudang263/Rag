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

        # Mirror mode: đích PHẢI nằm TRONG watch folder, vì ở chế độ này rclone sync
        # chính là bên "tạo file mới" cho FileWatcher (inotify trên INGEST_FOLDER)
        # bắt → phát Kafka event → dashboard. Nếu ghi ra thư mục sibling
        # (GDRIVE_ARCHIVE_DIR) thì không ai theo dõi và cả nhánh gdrive im lặng.
        # GDRIVE_ARCHIVE_DIR vẫn giữ nguyên vai trò archive của stream mode, nơi
        # worker tự copy bản vĩnh viễn sau khi tải-tạm (xem _handle_remote).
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

        # Gọi QdrantClient purge vector (bao gồm vector mồ côi)
        deleted_count = self._reconcile_deletions(
            deleted_files, destination_path, post_sync_files
        )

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

    def _reconcile_deletions(
        self,
        deleted_files: set[Path],
        destination_path: Path,
        post_sync_files: set[Path] | None = None,
    ) -> int:
        """
        Gọi lệnh purge vector trong Qdrant cho các file đã bị rclone xóa
        hoặc các vector mồ côi không còn tồn tại trên local.
        """
        qdrant_client = None
        try:
            from app.clients.qdrant_client import QdrantClient

            qdrant_client = QdrantClient()
        except Exception as exc:
            logger.warning("Không thể nạp QdrantClient để xóa vector: %s", exc)

        ingest_root = destination_path.parent  # /app/data/inbox

        active_rel_sources = set()
        if post_sync_files:
            for p in post_sync_files:
                try:
                    active_rel_sources.add(str(p.relative_to(ingest_root)))
                except ValueError:
                    active_rel_sources.add(p.name)

        sources_to_purge = set()
        unique_deleted_files = set()

        # 1. Các file bị xóa trực tiếp trong đợt sync này
        for path in deleted_files:
            unique_deleted_files.add(path.name)
            try:
                rel_src = str(path.relative_to(ingest_root))
            except ValueError:
                rel_src = str(path)
            sources_to_purge.add(rel_src)
            sources_to_purge.add(str(path))
            sources_to_purge.add(path.name)

        # 2. Reconcile với tất cả vector đang có trong Qdrant thuộc namespace gdrive/
        if qdrant_client:
            try:
                indexed_gdrive_sources = qdrant_client.get_all_sources(prefix="gdrive/")
                for indexed_src in indexed_gdrive_sources:
                    if indexed_src not in active_rel_sources:
                        logger.info(
                            "Phát hiện vector mồ côi trong Qdrant: '%s'. Purge...",
                            indexed_src,
                        )
                        sources_to_purge.add(indexed_src)
                        unique_deleted_files.add(indexed_src.split("/")[-1])
            except Exception as exc:
                logger.warning("Không thể quét danh sách source trong Qdrant: %s", exc)

        if not sources_to_purge:
            return 0

        for src in sources_to_purge:
            if qdrant_client:
                try:
                    qdrant_client.delete_by_source(src)
                    logger.info("Đã xóa vector của source_file '%s' trong Qdrant.", src)
                except Exception as exc:
                    logger.warning("Lỗi xóa vector '%s': %s", src, exc)

        return len(unique_deleted_files)
