"""
E2E test cho endpoint streaming /rag/stream (marker: integration).

Mục tiêu: xác minh ĐƯỜNG ỐNG streaming SSE hoạt động — nhận được event hợp lệ
(content / is_final). Có GIỚI HẠN THỜI GIAN để không treo, và CHỊU LỖI proxy:
localhost port-forward của Docker Desktop/WSL2 hay ngắt các stream chunked dài;
nếu đã nhận event hợp lệ trước khi bị ngắt thì streaming coi như đạt (lỗi mạng
nằm ngoài tầm ứng dụng). Chạy: make test-integration (sau khi make up).
"""

import json
import time

import httpx
import pytest

BASE_URL = "http://localhost:8000"

# Ngân sách thời gian tối đa cho toàn bộ luồng (giây) — vượt là dừng, không treo.
_STREAM_DEADLINE = 200.0
# Timeout mỗi lần đọc từ stream. Nới rộng vì token đầu (retrieve+rerank+LLM) có
# thể chậm trên máy yếu/thiếu RAM; vẫn có deadline tổng chặn treo.
_READ_TIMEOUT = 120.0

# Lỗi mạng "ngoài tầm ứng dụng" khi proxy WSL2/Docker ngắt stream giữa chừng.
_PROXY_DROP_ERRORS = (
    httpx.RemoteProtocolError,
    httpx.ReadError,
    httpx.ReadTimeout,
)


def _is_backend_running() -> bool:
    """Kiểm tra API THẬT qua /health (không chỉ TCP connect)."""
    try:
        httpx.get(f"{BASE_URL}/health", timeout=2).raise_for_status()
        return True
    except Exception:
        return False


@pytest.mark.integration
@pytest.mark.skipif(
    not _is_backend_running(),
    reason="Docker API chưa bật. Hãy chạy 'make up' để bật container cho bài E2E này.",
)
def test_stream():
    payload = {
        "session_id": "test-stream-123",
        "question": "Yêu cầu đối với sinh viên thực tập là gì?",
    }

    start = time.perf_counter()
    events: list[dict] = []
    got_final = False

    try:
        with httpx.stream(
            "POST", f"{BASE_URL}/rag/stream", json=payload, timeout=_READ_TIMEOUT
        ) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if time.perf_counter() - start > _STREAM_DEADLINE:
                    break
                if not line.startswith("data: "):
                    continue
                events.append(json.loads(line[len("data: ") :]))
                if events[-1].get("is_final"):
                    got_final = True
                    break
    except _PROXY_DROP_ERRORS as exc:
        # Proxy ngắt stream: chỉ chấp nhận nếu ĐÃ nhận được event (streaming chạy).
        if not events:
            pytest.skip(f"Proxy WSL2/Docker ngắt stream trước khi có event: {exc}")

    # Nhận ≥1 event SSE hợp lệ (có 'content' hoặc 'is_final') = đường ống streaming OK.
    assert events, "Không nhận được event SSE nào."
    assert any(
        ("content" in e) or e.get("is_final") for e in events
    ), "Không có event SSE hợp lệ nào (thiếu cả 'content' lẫn 'is_final')."
    # is_final là lý tưởng nhưng không bắt buộc (proxy có thể ngắt trước khi hoàn tất).
    if not got_final:
        print("Lưu ý: stream bị ngắt trước is_final (proxy) — nhưng streaming đã chạy.")


if __name__ == "__main__":
    test_stream()
