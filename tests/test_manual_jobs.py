import sys
import uuid
from pathlib import Path

import pytest
import requests

# Thêm thư mục src vào sys.path để import được module app
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

BASE_URL = "http://localhost:8000"


def _is_services_running() -> bool:
    """Kiểm tra service THẬT (redis PING + API /health), không chỉ TCP connect.
    Nhờ vậy khi port-forward WSL2/Docker kẹt (TCP nhận nhưng reset), test SKIP
    sạch thay vì FAIL."""
    try:
        import redis

        client = redis.from_url(
            "redis://localhost:6379/0", socket_connect_timeout=1, socket_timeout=1
        )
        if not client.ping():
            return False
        requests.get(f"{BASE_URL}/health", timeout=2).raise_for_status()
        return True
    except Exception:
        return False


@pytest.mark.integration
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
    response_get = requests.get(f"{BASE_URL}/jobs/{job_id}", timeout=10)
    assert (
        response_get.status_code == 200
    ), f"GET /jobs thất bại: {response_get.status_code} - {response_get.text}"
    body = response_get.json()
    assert body["status"] == "failed"

    print(f"--- 3. TEST POST /jobs/{job_id}/retry ---")
    response_post = requests.post(f"{BASE_URL}/jobs/{job_id}/retry", timeout=10)
    assert (
        response_post.status_code == 202
    ), f"POST /retry thất bại: {response_post.status_code} - {response_post.text}"


if __name__ == "__main__":
    test_api_manually()
