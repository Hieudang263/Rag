#!/usr/bin/env python3
"""
Phase 0 — De-risk: kiểm tra Google Drive Changes API có khả dụng không.
==========================================================================
Đây là script CHẨN ĐOÁN VỨT-ĐI (throwaway), KHÔNG phải code production. Mục tiêu:
xác định trước khi code Nửa A rằng `changes.list` của Service Account có thật sự
"thấy" file thay đổi trong folder mục tiêu hay không.

Bối cảnh (xem docs/streaming_pipeline_plan.md §4.1):
  - Changes API theo dõi "corpus" của Service Account. File nằm trong thư mục My Drive
    được share lẻ cho SA THƯỜNG KHÔNG xuất hiện trong feed → Changes API vô dụng.
  - File trong một Shared Drive (Google Workspace) mà SA là member thì thấy đầy đủ.

Cách chạy (trong môi trường có google-api-python-client):
    GDRIVE_CREDENTIALS_PATH=./capable-...json \
    GDRIVE_FOLDER_ID=<id_folder> \
        python scripts/test_gdrive_changes.py

Diễn giải kết quả:
  - Bước 1 in ra folder có `driveId` (Shared Drive) hay không (My Drive).
  - Bước 3 sau khi bạn sửa 1 file: nếu file XUẤT HIỆN trong changes → Changes API DÙNG
    ĐƯỢC (đi nhánh Drive Changes API). Nếu RỖNG → dùng rclone+inotify (mặc định plan).
"""

from __future__ import annotations

import os
import sys

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]


def _fail(msg: str) -> None:
    print(f"\n[✗] {msg}")
    sys.exit(1)


def main() -> None:
    creds_path = os.environ.get(
        "GDRIVE_CREDENTIALS_PATH", "capable-pixel-502006-s9-9c063f70552b.json"
    )
    folder_id = os.environ.get("GDRIVE_FOLDER_ID", "")

    if not folder_id:
        _fail("Chưa set GDRIVE_FOLDER_ID. Ví dụ: GDRIVE_FOLDER_ID=<id> python ...")
    if not os.path.exists(creds_path):
        _fail(f"Không thấy file credential Service Account: {creds_path}")

    try:
        from google.oauth2 import service_account  # type: ignore
        from googleapiclient.discovery import build  # type: ignore
    except ImportError:
        _fail(
            "Thiếu thư viện. Cài tạm để chạy chẩn đoán:\n"
            "    pip install google-api-python-client google-auth"
        )

    creds = service_account.Credentials.from_service_account_file(
        creds_path, scopes=SCOPES
    )
    drive = build("drive", "v3", credentials=creds, cache_discovery=False)

    # ── Bước 1: folder thuộc Shared Drive hay My Drive? ──────────────────────
    print("── Bước 1: Xác định loại folder ──")
    meta = (
        drive.files()
        .get(fileId=folder_id, fields="id,name,driveId", supportsAllDrives=True)
        .execute()
    )
    drive_id = meta.get("driveId")
    print(f"    Folder: {meta.get('name')} (id={meta.get('id')})")
    if drive_id:
        print(f"[✓] Nằm trong SHARED DRIVE (driveId={drive_id}) → Changes API hứa hẹn.")
    else:
        print(
            "[!] Nằm trong MY DRIVE (không có driveId). Changes API của SA RẤT có thể "
            "KHÔNG thấy file → nghiêng về rclone+inotify."
        )

    # ── Bước 2: lấy start page token ─────────────────────────────────────────
    print("\n── Bước 2: Lấy startPageToken ──")
    token_kwargs = {"supportsAllDrives": True}
    if drive_id:
        token_kwargs["driveId"] = drive_id
    start = drive.changes().getStartPageToken(**token_kwargs).execute()
    page_token = start.get("startPageToken")
    print(f"    startPageToken = {page_token}")

    # ── Bước 3: sửa 1 file rồi kiểm tra feed ─────────────────────────────────
    print("\n── Bước 3: Kiểm tra feed thay đổi ──")
    input(
        "    → Bây giờ mở trình duyệt, THÊM hoặc SỬA 1 file trong folder này, "
        "lưu lại, rồi nhấn Enter tại đây..."
    )

    list_kwargs = {
        "pageToken": page_token,
        "spaces": "drive",
        "includeItemsFromAllDrives": True,
        "supportsAllDrives": True,
        "fields": "changes(fileId,file(name,parents,trashed,mimeType)),newStartPageToken",
    }
    if drive_id:
        list_kwargs["driveId"] = drive_id
    resp = drive.changes().list(**list_kwargs).execute()
    changes = resp.get("changes", [])

    print(f"    Số thay đổi nhận được: {len(changes)}")
    for ch in changes:
        f = ch.get("file") or {}
        in_folder = folder_id in (f.get("parents") or [])
        mark = "★ (thuộc folder mục tiêu)" if in_folder else ""
        print(f"      - {f.get('name')} [{ch.get('fileId')}] {mark}")

    # ── Kết luận ─────────────────────────────────────────────────────────────
    print("\n── KẾT LUẬN ──")
    if changes:
        print(
            "[✓] Changes API THẤY thay đổi → khả thi. Có thể đi nhánh Drive Changes API\n"
            "    (nhớ vẫn cần lọc theo parents nếu folder lồng nhau)."
        )
    else:
        print(
            "[✗] Feed RỖNG → Changes API KHÔNG đáng tin với setup hiện tại.\n"
            "    Khuyến nghị: đi nhánh rclone+inotify (mặc định trong plan)."
        )


if __name__ == "__main__":
    main()
