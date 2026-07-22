import sys
import uuid
from pathlib import Path

import pytest
import requests

# Thêm thư mục src vào sys.path để import được module app
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import socket

BASE_URL = "http://localhost:8000"


def _is_services_running() -> bool:
    try:
        with (
            socket.create_connection(("localhost", 8000), timeout=0.5),
            socket.create_connection(("localhost", 6379), timeout=0.5),
        ):
            return True
    except OSError:
        return False


@pytest.mark.skipif(
    not _is_services_running(),
    reason="Docker Redis/API chưa bật. Hãy chạy 'make up' để kích hoạt bài test tích hợp này.",
)
def test_api_manually():
    print("--- 1. TẠO DỮ LIỆU FAKE TRONG REDIS ---")
    import os

    from app.core.job_store import JobStore

    # Khởi tạo một store hoàn toàn mới trỏ về localhost
    # do test này chạy trực tiếp trên WSL (ngoài Docker)
    os.environ["CELERY_BROKER_URL"] = "redis://localhost:6379/0"
    job_store = JobStore()

    job_id = f"test-manual-{uuid.uuid4().hex[:6]}"
    job_store.create_job(job_id)
    job_store.update_job_status(job_id, "running")
    job_store.update_job_status(
        job_id, "failed", error_message="Lỗi mô phỏng từ người dùng"
    )
    print(f"Đã tạo job thất bại: {job_id}\n")

    print(f"--- 2. TEST GET /jobs/{job_id} ---")
    response_get = requests.get(f"{BASE_URL}/jobs/{job_id}")
    if response_get.status_code == 200:
        print("GET Thành công! Kết quả JSON:")
        import json

        print(json.dumps(response_get.json(), indent=2, ensure_ascii=False))
    else:
        print(f"Lỗi GET: {response_get.status_code} - {response_get.text}")
    print("\n")

    print(f"--- 3. TEST POST /jobs/{job_id}/retry ---")
    response_post = requests.post(f"{BASE_URL}/jobs/{job_id}/retry")
    if response_post.status_code == 202:
        print("POST Thành công (Mã 202 Accepted)! Kết quả JSON:")
        print(json.dumps(response_post.json(), indent=2, ensure_ascii=False))
    else:
        print(f"Lỗi POST: {response_post.status_code} - {response_post.text}")


if __name__ == "__main__":
    test_api_manually()
