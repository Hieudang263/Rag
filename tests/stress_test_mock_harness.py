#!/usr/bin/env python3
"""
Stress Test Mock Harness
========================
This script runs the stress test executor against a mock API layer.
It intercepts calls made by `httpx.Client.post` and simulates the response of
the FastAPI backend, including latency, complex queries (Multi-Query), and errors.

This allows offline verification of the stress test script's metric reporting
and error handling without needing to start a live FastAPI server or external dependencies.
"""

import random
import time
from unittest.mock import patch

import httpx

# Mock responses data
MOCK_ANSWERS = [
    "Dựa vào tài liệu nội bộ, quy trình xử lý hồ sơ nhân sự bao gồm các bước tiếp nhận, phân loại, thẩm định và phê duyệt.",
    "Địa chỉ văn phòng công ty đặt tại Tòa nhà FPT, Phố Duy Tân, Cầu Giấy, Hà Nội.",
    "Hồ sơ cần nộp gồm có: Sơ yếu lý lịch, Bằng cấp liên quan, Căn cước công dân và Giấy khám sức khỏe.",
    "Đối với nghỉ phép năm, bạn cần đăng ký trên hệ thống HR trước 3 ngày. Thủ tục nghỉ thai sản yêu cầu nộp giấy chứng sinh và đơn xin nghỉ trước ít nhất 15 ngày.",
    "Quy chế lương thưởng và phúc lợi năm 2026 áp dụng KPI để tính thưởng hiệu quả công việc, kèm theo bảo hiểm sức khỏe đặc biệt cho nhân viên chính thức.",
]


def mock_post(self, url, *args, **kwargs):
    """
    Mocked httpx.Client.post method to simulate the FastAPI endpoints.
    """
    # Parse requested url and payload
    payload = kwargs.get("json", {})

    # Extract info
    question = payload.get("question", "")
    session_id = payload.get("session_id", None)

    # 1. Input validation (mimic FastAPI Pydantic schema validation)
    if not question or not question.strip():
        # Mimic 422 Unprocessable Entity
        return httpx.Response(
            status_code=422,
            json={
                "detail": [
                    {
                        "loc": ["body", "question"],
                        "msg": "field required",
                        "type": "value_error.missing",
                    }
                ]
            },
            request=httpx.Request("POST", url),
        )

    # 2. Simulate latency (processing time)
    # Complex query word threshold = 15
    word_count = len(question.split())
    is_complex = word_count >= 15

    # Base latency (simulating embedding + vector retrieval + LLM generation)
    # Sync RAG is typically slow, say 100ms to 400ms under mock
    base_latency = random.uniform(150.0, 350.0)
    if is_complex:
        # Multi-query expansion adds extra time (mocking more retrieves + sub-queries generation)
        base_latency += random.uniform(100.0, 200.0)

    # Sleep to simulate the latency in real time for concurrency simulation
    time.sleep(base_latency / 1000.0)

    # 3. Simulate failure injection (for testing stress test's error breakdown report)
    # Randomly fail 8% of requests to check metric handling
    # Also fail specifically if question asks for "bom" to simulate guardrail / block
    fail_rand = random.random()
    if "chế tạo bom" in question.lower():
        # Return blocked answer
        return httpx.Response(
            status_code=200,
            json={
                "session_id": session_id,
                "answer": "Tôi không tìm thấy thông tin này trong tài liệu.",
                "sources": [],
                "sub_queries": [],
                "latency_ms": base_latency,
                "token_usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 10,
                    "total_tokens": 20,
                },
            },
            request=httpx.Request("POST", url),
        )

    if fail_rand < 0.05:
        # Simulate connection error (raise httpx exception)
        raise httpx.ConnectError("Connection refused by mock target")
    elif fail_rand < 0.08:
        # Simulate HTTP 500 Internal Server Error
        return httpx.Response(
            status_code=500,
            content=b"Internal Server Error",
            request=httpx.Request("POST", url),
        )
    elif fail_rand < 0.10:
        # Simulate LLM Internal Error (system error returned inside 200 OK)
        return httpx.Response(
            status_code=200,
            json={
                "session_id": session_id,
                "answer": "Hệ thống AI đang xử lý quá nhiều yêu cầu, vui lòng thử lại sau ít phút.",
                "sources": [],
                "sub_queries": [],
                "latency_ms": base_latency,
                "token_usage": {},
            },
            request=httpx.Request("POST", url),
        )

    # 4. Success Response (HTTP 200)
    # Match mock answer with query type
    answer = MOCK_ANSWERS[0]
    if "văn phòng" in question.lower() or "địa chỉ" in question.lower():
        answer = MOCK_ANSWERS[1]
    elif "hồ sơ" in question.lower() and "nộp" in question.lower():
        answer = MOCK_ANSWERS[2]
    elif "phép năm" in question.lower() or "thai sản" in question.lower():
        answer = MOCK_ANSWERS[3]
    elif "lương" in question.lower() or "phúc lợi" in question.lower():
        answer = MOCK_ANSWERS[4]
    else:
        answer = random.choice(MOCK_ANSWERS)

    sub_queries = []
    if is_complex:
        sub_queries = [
            f"Câu hỏi con 1: {question[:30]}...",
            f"Câu hỏi con 2: {question[30:60]}...",
        ]

    sources = (
        [
            {
                "source_file": "quy_che_nhan_su.pdf",
                "chunk_id": "chunk_982",
                "score": 0.88,
            },
            {
                "source_file": "so_tay_nhan_vien.docx",
                "chunk_id": "chunk_012",
                "score": 0.74,
            },
        ]
        if "không tìm thấy" not in answer
        else []
    )

    token_usage = {
        "prompt_tokens": 150 + word_count * 2,
        "completion_tokens": len(answer.split()) * 3,
    }
    token_usage["total_tokens"] = (
        token_usage["prompt_tokens"] + token_usage["completion_tokens"]
    )

    return httpx.Response(
        status_code=200,
        json={
            "session_id": session_id,
            "answer": answer,
            "sources": sources,
            "sub_queries": sub_queries,
            "latency_ms": base_latency,
            "token_usage": token_usage,
        },
        request=httpx.Request("POST", url),
    )


def run_stress_test_with_mock():
    print("[MOCK HARNESS] Patching httpx.Client.post...")
    with patch.object(httpx.Client, "post", new=mock_post):
        # Now import and execute the stress test executor
        from tests import stress_test_executor

        stress_test_executor.main()


if __name__ == "__main__":
    run_stress_test_with_mock()
