#!/usr/bin/env python3
"""
test_rag_empty_index.py
Verify task 3.4.1: POST /rag/ask khi index rỗng -> HTTP 200, không gọi LLM,
trả về message hướng dẫn ingest.

Yêu cầu: pip install requests
Chạy:    python3 test_rag_empty_index.py
         API_URL=http://localhost:8000 python3 test_rag_empty_index.py
"""

import json
import os
import sys

import requests

API_URL = os.environ.get("API_URL", "http://localhost:8000")
ENDPOINT = f"{API_URL}/rag/ask"
QUESTION = "Tài liệu này nói về gì?"

PASS = 0
FAIL = 0


def log_pass(msg: str):
    global PASS
    print(f"  [PASS] {msg}")
    PASS += 1


def log_fail(msg: str):
    global FAIL
    print(f"  [FAIL] {msg}")
    FAIL += 1


def main():
    print("== Test 3.4.1: Graceful empty-index cho POST /rag/ask ==")
    print(f"Endpoint: {ENDPOINT}")
    print()

    # ---------------------------------------------------------------
    # Test case: gọi /rag/ask khi collection rỗng (hoặc chưa tồn tại)
    # ---------------------------------------------------------------
    print("--- Case: index rỗng ---")

    try:
        resp = requests.post(
            ENDPOINT,
            headers={"Content-Type": "application/json"},
            json={"question": QUESTION},
            timeout=30,
        )
        http_status = resp.status_code
        body = resp.text
    except requests.exceptions.RequestException as e:
        http_status = 0
        body = str(e)

    print(f"HTTP status: {http_status}")
    print(f"Body: {body}")
    print()

    # 1) Kiểm tra status code phải là 200 (không phải 404/500)
    if http_status == 200:
        log_pass("HTTP status = 200")
    else:
        log_fail(f"HTTP status = {http_status} (expected 200)")

    # 2-4) Kiểm tra các field trong JSON
    # (dùng json builtin của Python, không cần phụ thuộc jq như bản .sh)
    try:
        data = json.loads(body)
    except (json.JSONDecodeError, TypeError):
        data = None

    if data is not None:
        confidence = data.get("confidence", "")
        sources = data.get("sources", [])
        answer = data.get("answer", "") or ""
        sources_len = len(sources) if isinstance(sources, list) else -1

        # 2) Kiểm tra confidence = "no_data"
        if confidence == "no_data":
            log_pass("confidence = 'no_data'")
        else:
            log_fail(f"confidence = '{confidence}' (expected 'no_data')")

        # 3) Kiểm tra sources rỗng
        if sources_len == 0:
            log_pass("sources = [] (rỗng)")
        else:
            log_fail(f"sources length = {sources_len} (expected 0)")

        # 4) Kiểm tra answer có message hướng dẫn, không phải câu trả lời LLM thật
        if "ingest" in answer.lower():
            log_pass(f"answer chứa hướng dẫn ingest: \"{answer}\"")
        else:
            log_fail(f"answer không có hướng dẫn ingest: \"{answer}\"")
    else:
        print("  (Response không phải JSON hợp lệ — bỏ qua check field-level, chỉ check HTTP status ở trên)")

    # -----------------------------------------------------------------
    print()
    print(f"== Kết quả: {PASS} passed, {FAIL} failed ==")

    sys.exit(1 if FAIL > 0 else 0)


if __name__ == "__main__":
    main()
