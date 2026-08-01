#!/usr/bin/env python3
"""
test_ingest.py
Contract test: POST /ingest/run -> poll GET /jobs/{id} đến succeeded ->
GET /search?q=... -> assert kết quả không rỗng.

Viết dạng hàm để dễ mở rộng: thêm 1 check mới = thêm 1 hàm + gọi trong main().

Yêu cầu: pip install requests
Chạy:    python3 test_ingest.py

Biến môi trường (giống bản .sh):
  BASE_URL, SEARCH_QUERY, MAX_RETRIES, POLL_INTERVAL
"""

import json
import os
import sys
import time

import requests

BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000")
SEARCH_QUERY = os.environ.get("SEARCH_QUERY", "ingestion pipeline")
MAX_RETRIES = int(os.environ.get("MAX_RETRIES", "60"))  # 60 x 2s = 120s timeout chờ job
POLL_INTERVAL = int(os.environ.get("POLL_INTERVAL", "2"))

RED = "\033[0;31m"
GREEN = "\033[0;32m"
NC = "\033[0m"

JOB_ID = None


def fail(message: str):
    print(f"{RED}[FAIL]{NC} {message}", file=sys.stderr)
    sys.exit(1)


def trigger_ingest():
    global JOB_ID
    print(f"1) POST {BASE_URL}/ingest/run ...")
    resp = requests.post(f"{BASE_URL}/ingest/run", timeout=10)

    if resp.status_code == 409:
        fail("Folder đang bị lock bởi job khác (HTTP 409). Hãy đợi job hiện tại xong rồi thử lại.")
    if resp.status_code not in (200, 202):
        fail(f"POST /ingest/run trả về HTTP {resp.status_code}. Body: {resp.text}")

    try:
        JOB_ID = resp.json().get("job_id", "")
    except (ValueError, json.JSONDecodeError):
        JOB_ID = ""

    if not JOB_ID:
        fail(f"Không lấy được job_id từ response: {resp.text}")
    print(f"   -> job_id={JOB_ID}")


def poll_job_until_succeeded():
    print(f"2) Polling GET {BASE_URL}/jobs/{JOB_ID} ...")
    attempt = 1
    while attempt <= MAX_RETRIES:
        raw = requests.get(f"{BASE_URL}/jobs/{JOB_ID}", timeout=10)
        try:
            job_res = raw.json()
        except (ValueError, json.JSONDecodeError):
            job_res = {}
        job_status = job_res.get("status", "")

        if job_status == "succeeded":
            print(f"   -> status=succeeded (attempt {attempt})")
            return
        elif job_status == "failed":
            err_msg = job_res.get("error_message", "")
            fail(f"Job {JOB_ID} thất bại: {err_msg or 'unknown error'}")
        else:
            print(f"   -> attempt {attempt}: status={job_status or 'unknown'}, chờ {POLL_INTERVAL}s...")

        time.sleep(POLL_INTERVAL)
        attempt += 1

    fail(f"Timeout: job {JOB_ID} không xong sau {MAX_RETRIES * POLL_INTERVAL}s.")


def run_search_and_assert_non_empty():
    print(f"3) GET {BASE_URL}/search?q=... ...")
    resp = requests.get(f"{BASE_URL}/search", params={"q": SEARCH_QUERY}, timeout=10)

    if resp.status_code != 200:
        fail(f"GET /search trả về HTTP {resp.status_code}. Body: {resp.text}")

    try:
        data = resp.json()
        count = len(data)
    except (ValueError, json.JSONDecodeError, TypeError):
        fail(f"Response /search không phải JSON array hợp lệ: {resp.text}")
        return

    if count == 0:
        fail(f"Mảng kết quả /search rỗng cho query '{SEARCH_QUERY}'.")
    print(f"   -> nhận được {count} kết quả")


def main():
    trigger_ingest()
    poll_job_until_succeeded()
    run_search_and_assert_non_empty()

    print(f"{GREEN}INGEST+SEARCH TEST PASSED{NC}")
    sys.exit(0)


if __name__ == "__main__":
    main()
