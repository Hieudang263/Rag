#!/usr/bin/env python3
"""
CLI script đồng bộ tài liệu từ Google Drive về inbox local và kích hoạt Ingestion.
Sử dụng:
    poetry run python scripts/sync_gdrive.py [FOLDER_ID]
"""

from __future__ import annotations

import sys
from pathlib import Path

# Thêm src vào sys.path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from app.core.config import settings
from app.tasks.gdrive_task import sync_gdrive_task


def main() -> None:
    folder_id = sys.argv[1] if len(sys.argv) > 1 else settings.gdrive_folder_id

    if not folder_id:
        print("❌ LỖI: Thiếu Google Drive Folder ID.")
        print("Sử dụng: poetry run python scripts/sync_gdrive.py <FOLDER_ID>")
        print("Hoặc cấu hình GDRIVE_FOLDER_ID trong file .env")
        sys.exit(1)

    print(
        f"🚀 Bắt đầu gửi yêu cầu đồng bộ Google Drive (Folder ID: {folder_id}) cho Celery Worker..."
    )
    print("Đang xử lý đồng bộ ngầm, vui lòng đợi (có thể mất vài phút)...")

    # Gửi task vào Celery (chạy trong container worker để có thể kết nối tới Qdrant)
    task = sync_gdrive_task.delay(folder_id=folder_id)

    try:
        # Chờ kết quả từ worker (cần Redis chạy để nhận kết quả)
        res = task.get(timeout=3600)
    except Exception as exc:
        print(f"❌ Đồng bộ thất bại hoặc quá thời gian: {exc}")
        sys.exit(1)

    if res.get("status") == "error":
        print(f"❌ Đồng bộ thất bại: {res.get('message')}")
        sys.exit(1)

    print(
        f"✅ Đã đồng bộ xong! Tải mới: {res.get('downloaded', 0)} files, "
        f"Bỏ qua: {res.get('skipped', 0)} files, Xóa: {res.get('deleted', 0)} files."
    )

    if "ingest_job_id" in res:
        print("⚡ Ingestion Pipeline đã được kích hoạt:")
        print(f"🎉 Job ID: {res['ingest_job_id']} (Mode: {res.get('ingest_mode')})")


if __name__ == "__main__":
    main()
