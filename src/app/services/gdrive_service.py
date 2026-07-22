"""
Google Drive Sync Service
=========================
Đồng bộ đệ quy tài liệu từ Google Drive về thư mục local inbox
thông qua Google Service Account.
"""

from __future__ import annotations

import io
import json
import logging
from pathlib import Path
from typing import Any

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

from app.core.config import settings

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]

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

# Google Workspace Native MIME types export mapping
GOOGLE_MIME_EXPORTS = {
    "application/vnd.google-apps.document": (
        "application/pdf",
        ".pdf",
    ),
    "application/vnd.google-apps.spreadsheet": (
        "text/csv",
        ".csv",
    ),
}


class GoogleDriveSyncService:
    def __init__(self) -> None:
        self.creds = self._load_credentials()
        self.service = (
            build("drive", "v3", credentials=self.creds) if self.creds else None
        )

    def _load_credentials(self) -> service_account.Credentials | None:
        """
        Nạp credentials theo thứ tự ưu tiên:
        1. File JSON theo settings.gdrive_credentials_path
        2. Chuỗi JSON từ settings.gdrive_service_account_json (env var)
        """
        key_path = Path(settings.gdrive_credentials_path)
        if not key_path.is_absolute():
            # Nếu chạy trong Docker, thư mục gốc là /app
            if Path("/app").exists():
                project_root = Path("/app")
            else:
                # Nếu chạy local, lùi 4 cấp để ra root project
                # (vượt qua src/app/services/)
                project_root = Path(__file__).parent.parent.parent.parent
            key_path = project_root / settings.gdrive_credentials_path

        if key_path.exists():
            logger.info("Nạp Google Drive credentials từ file: %s", key_path)
            try:
                return service_account.Credentials.from_service_account_file(
                    str(key_path), scopes=SCOPES
                )
            except Exception as exc:
                logger.error(
                    "Không thể đọc credentials từ file '%s': %s", key_path, exc
                )
                return None

        if settings.gdrive_service_account_json:
            logger.info("Nạp Google Drive credentials từ biến môi trường JSON")
            try:
                info = json.loads(settings.gdrive_service_account_json)
                return service_account.Credentials.from_service_account_info(
                    info, scopes=SCOPES
                )
            except json.JSONDecodeError as exc:
                logger.error("GDRIVE_SERVICE_ACCOUNT_JSON không hợp lệ: %s", exc)
                return None

        logger.warning(
            "Không tìm thấy Google Drive credentials (file '%s' hoặc biến env).",
            settings.gdrive_credentials_path,
        )
        return None

    def sync_folder(
        self, folder_id: str | None = None, target_dir: str | None = None
    ) -> dict[str, Any]:
        """
        Đồng bộ toàn bộ file từ Google Drive folder về target_dir.
        """
        if not self.service:
            logger.error("Google Drive Service chưa được khởi tạo (thiếu credentials).")
            return {
                "status": "error",
                "message": "Missing credentials",
                "files_downloaded": 0,
            }

        target_folder_id = folder_id or settings.gdrive_folder_id
        if not target_folder_id:
            logger.error("GDRIVE_FOLDER_ID chưa được cấu hình.")
            return {
                "status": "error",
                "message": "Missing folder_id",
                "files_downloaded": 0,
            }

        destination_path = Path(target_dir or settings.ingest_folder) / "gdrive"
        if str(destination_path).startswith("/app") and not Path("/app").exists():
            project_root = Path(__file__).parent.parent.parent.parent
            destination_path = project_root / "data" / "inbox" / "gdrive"

        destination_path.mkdir(parents=True, exist_ok=True)

        downloaded_count = 0
        skipped_count = 0
        failed_count = 0
        deleted_count = 0

        logger.info("Bắt đầu đồng bộ Google Drive Folder ID: %s", target_folder_id)

        try:
            active_drive_files: set[Path] = set()
            downloaded_count, skipped_count, failed_count = self._sync_recursive(
                parent_id=target_folder_id,
                current_local_dir=destination_path,
                active_drive_files=active_drive_files,
            )

            # Kích hoạt lại tính năng xóa nhưng CHỈ XÓA bên trong data/inbox/gdrive
            deleted_count = self._reconcile_deletions(
                destination_path, active_drive_files
            )
            return {
                "status": "success",
                "folder_id": target_folder_id,
                "downloaded": downloaded_count,
                "skipped": skipped_count,
                "deleted": deleted_count,
                "failed": failed_count,
            }
        except Exception as exc:
            logger.error("Lỗi trong quá trình đồng bộ Google Drive: %s", exc)
            return {
                "status": "error",
                "message": str(exc),
                "downloaded": downloaded_count,
                "skipped": skipped_count,
                "deleted": deleted_count,
                "failed": failed_count,
            }

    def _reconcile_deletions(self, root_dir: Path, active_files: set[Path]) -> int:
        """
        Xóa các tệp local và purge vector trong Qdrant
        nếu tệp đó không còn tồn tại trên Google Drive.
        """
        deleted_count = 0
        if not root_dir.exists():
            return 0

        # Nạp QdrantClient để xóa vector nếu khả dụng
        qdrant_client = None
        try:
            from app.clients.qdrant_client import QdrantClient

            qdrant_client = QdrantClient()
        except Exception as exc:
            logger.warning("Không thể nạp QdrantClient để xóa vector: %s", exc)

        for path in list(root_dir.rglob("*")):
            if path.is_file():
                ext = path.suffix.lower()
                if ext in SUPPORTED_EXTENSIONS:
                    resolved_path = path.resolve()
                    if resolved_path not in active_files:
                        logger.info(
                            "Phát hiện file đã bị xóa trên Google Drive: %s. "
                            "Tiến hành xóa local và purge vector Qdrant...",
                            path,
                        )
                        # 1. Purge vector points trong Qdrant DB
                        if qdrant_client:
                            try:
                                qdrant_client.delete_by_source(str(path))
                                logger.info(
                                    "Đã xóa vector của file '%s' trong Qdrant.", path
                                )
                            except Exception as exc:
                                logger.warning(
                                    "Không thể xóa vector của file '%s' "
                                    "trong Qdrant: %s",
                                    path,
                                    exc,
                                )

                        # 2. Xóa file local
                        try:
                            path.unlink()
                            deleted_count += 1
                        except Exception as exc:
                            logger.error("Xóa file local '%s' thất bại: %s", path, exc)

        # Xóa các thư mục con rỗng còn sót lại
        for path in sorted(root_dir.rglob("*"), reverse=True):
            if path.is_dir() and not any(path.iterdir()):
                try:
                    path.rmdir()
                except Exception:
                    pass

        return deleted_count

    def _sync_recursive(
        self,
        parent_id: str,
        current_local_dir: Path,
        active_drive_files: set[Path],
    ) -> tuple[int, int, int]:
        """Duyệt đệ quy và tải toàn bộ file/subfolder."""
        downloaded = 0
        skipped = 0
        failed = 0

        query = f"'{parent_id}' in parents and trashed = false"
        page_token = None

        while True:
            response = (
                self.service.files()
                .list(
                    q=query,
                    spaces="drive",
                    fields=(
                        "nextPageToken, files(id, name, mimeType, md5Checksum, size)"
                    ),
                    pageToken=page_token,
                )
                .execute()
            )

            items = response.get("files", [])
            for item in items:
                file_id = item["id"]
                name = item["name"]
                mime_type = item["mimeType"]

                # Nếu là folder -> Duyệt đệ quy
                if mime_type == "application/vnd.google-apps.folder":
                    sub_dir = current_local_dir / name
                    sub_dir.mkdir(parents=True, exist_ok=True)
                    d, s, f = self._sync_recursive(file_id, sub_dir, active_drive_files)
                    downloaded += d
                    skipped += s
                    failed += f
                    continue

                # Nếu là file -> Tải về nếu hợp lệ
                try:
                    file_path, res = self._download_file(item, current_local_dir)
                    if file_path:
                        active_drive_files.add(file_path.resolve())
                    if res == "downloaded":
                        downloaded += 1
                    elif res == "skipped":
                        skipped += 1
                except Exception as exc:
                    logger.error("Tải file '%s' (%s) thất bại: %s", name, file_id, exc)
                    failed += 1

            page_token = response.get("nextPageToken", None)
            if not page_token:
                break

        return downloaded, skipped, failed

    def _download_file(self, item: dict, local_dir: Path) -> tuple[Path | None, str]:
        """Tải 1 file cụ thể về ổ cứng."""
        file_id = item["id"]
        name = item["name"]
        mime_type = item["mimeType"]

        local_file_path = local_dir / name

        # Xử lý Google Workspace docs/sheets (export sang pdf/csv)
        export_mime = None
        if mime_type in GOOGLE_MIME_EXPORTS:
            export_mime, ext = GOOGLE_MIME_EXPORTS[mime_type]
            if not name.endswith(ext):
                name += ext
            local_file_path = local_dir / name

        ext = local_file_path.suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            logger.debug("Bỏ qua file '%s' không đúng định dạng hỗ trợ (%s)", name, ext)
            return None, "skipped"

        # Tải file từ Drive
        if export_mime:
            request = self.service.files().export_media(
                fileId=file_id, mimeType=export_mime
            )
        else:
            request = self.service.files().get_media(fileId=file_id)

        fh = io.BytesIO()
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()

        content = fh.getvalue()

        # Kiểm tra nếu file local đã có sẵn và nội dung y hệt -> Skip
        if local_file_path.exists():
            if local_file_path.read_bytes() == content:
                logger.debug("File '%s' đã tồn tại và không thay đổi → Skip", name)
                return local_file_path, "skipped"

        local_file_path.write_bytes(content)
        logger.info("Đã đồng bộ file từ Google Drive: %s", local_file_path)
        return local_file_path, "downloaded"
