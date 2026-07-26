#!/usr/bin/env python3
"""
CLI script đồng bộ tài liệu từ Google Drive về inbox local và kích hoạt Ingestion.
Gọi API `POST /ingest/gdrive` (Kafka-native, đã bỏ Celery).

Sử dụng:
    python scripts/sync_gdrive.py [FOLDER_ID]
    API_URL=http://localhost:8000 python scripts/sync_gdrive.py <FOLDER_ID>
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

API_URL = os.environ.get("API_URL", "http://localhost:8000")


def main() -> None:
    folder_id = sys.argv[1] if len(sys.argv) > 1 else os.environ.get(
        "GDRIVE_FOLDER_ID", ""
    )

    print(f"🚀 Gọi API đồng bộ Google Drive qua {API_URL}/ingest/gdrive ...")
    print("rclone sync + reconcile chạy đồng bộ, sau đó phát per-file event vào Kafka.")

    url = f"{API_URL}/ingest/gdrive"
    if folder_id:
        url += "?" + urllib.parse.urlencode({"folder_id": folder_id})

    req = urllib.request.Request(url, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=3600) as resp:
            res = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        print(f"❌ API lỗi {exc.code}: {exc.read().decode(errors='ignore')}")
        sys.exit(1)
    except Exception as exc:  # noqa: BLE001
        print(f"❌ Không gọi được API (đã 'make up' chưa?): {exc}")
        sys.exit(1)

    sync = res.get("sync", {})
    print(
        f"✅ Sync xong! Tải mới: {sync.get('downloaded', 0)}, "
        f"Bỏ qua: {sync.get('skipped', 0)}, Xóa: {sync.get('deleted', 0)}."
    )
    print(
        f"⚡ Ingestion Pipeline kích hoạt — Job ID: {res.get('job_id')} "
        f"(docs_total={res.get('docs_total')}, mode={res.get('mode')})"
    )


if __name__ == "__main__":
    main()
