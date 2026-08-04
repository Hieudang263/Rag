#!/usr/bin/env python3
"""
test_e2e_async.py
E2E ASYNC INGESTION TEST SUITE (AUTO-POLLING)

Yêu cầu: pip install requests
Chạy:    python3 test_e2e_async.py
"""

import atexit
import json
import os
import sys
import time

import requests

# ── Màu sắc terminal ──────────────────────────────
GREEN = "\033[0;32m"
RED = "\033[0;31m"
CYAN = "\033[0;36m"
YELLOW = "\033[1;33m"
MAGENTA = "\033[0;35m"
BOLD = "\033[1m"
DIM = "\033[2m"
NC = "\033[0m"

BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8000")
INBOX_DIR = "data/inbox"
DUMMY_FILE = os.path.join(INBOX_DIR, "test_e2e_dummy.txt")

DUMMY_CREATED = False


# ── Helper functions ──────────────────────────────
def print_cmd(cmd: str):
    print(f"{DIM}  $ {cmd}{NC}")


def print_response(text: str):
    print(f"{DIM}  → Response:{NC}")
    try:
        parsed = json.loads(text)
        pretty = json.dumps(parsed, indent=4, ensure_ascii=False)
        for line in pretty.splitlines():
            print(f"     {line}")
    except (json.JSONDecodeError, TypeError):
        print(f"     {text}")


def print_section(title: str):
    print(f"\n{CYAN}{BOLD}══════════════════════════════════════════════{NC}")
    print(f"{CYAN}{BOLD}  {title}{NC}")
    print(f"{CYAN}{BOLD}══════════════════════════════════════════════{NC}")


def cleanup():
    if DUMMY_CREATED and os.path.exists(DUMMY_FILE):
        os.remove(DUMMY_FILE)
        print(f"\n{DIM}[Cleanup] Đã xóa file dummy.{NC}")


atexit.register(cleanup)


def main():
    global DUMMY_CREATED

    print(f"{CYAN}======================================================{NC}")
    print(f"{CYAN} 🚀 E2E ASYNC INGESTION TEST SUITE (AUTO-POLLING) 🚀 {NC}")
    print(f"{CYAN}======================================================{NC}")

    # ─────────────────────────────────────────────
    # BƯỚC 0: Chuẩn bị dữ liệu test
    # ─────────────────────────────────────────────
    print_section("0. CHUẨN BỊ DỮ LIỆU")

    os.makedirs(INBOX_DIR, exist_ok=True)
    file_count = len(
        [f for f in os.listdir(INBOX_DIR) if os.path.isfile(os.path.join(INBOX_DIR, f))]
    )

    if file_count == 0:
        with open(DUMMY_FILE, "w", encoding="utf-8") as f:
            f.write("This is an automated test document from the E2E script.\n")
        DUMMY_CREATED = True
        print(f"{YELLOW}[AUTO]{NC} Inbox rỗng → tự tạo file dummy 'test_e2e_dummy.txt'.")
    else:
        print(f"{GREEN}[OK]{NC} Inbox có {YELLOW}{file_count}{NC} file sẵn sàng xử lý.")

    # ─────────────────────────────────────────────
    # BƯỚC 1: Health Check
    # ─────────────────────────────────────────────
    print_section("1. HEALTH CHECK")

    print(f"{BOLD}▶ Kiểm tra API còn sống không:{NC}")
    print_cmd(f"curl -s -f {BASE_URL}/health")
    try:
        resp = requests.get(f"{BASE_URL}/health", timeout=5)
        resp.raise_for_status()
        print(f"{GREEN}   [PASS] API đang chạy. ✓{NC}")
    except requests.exceptions.RequestException:
        print(f"{RED}   [FAIL] API không phản hồi! Hãy đảm bảo docker-compose đang chạy.{NC}")
        sys.exit(1)

    # ─────────────────────────────────────────────
    # BƯỚC 2: Kích hoạt Ingestion
    # ─────────────────────────────────────────────
    print_section("2. KÍCH HOẠT INGESTION")

    print(f"{BOLD}▶ Bắn API: POST /ingest/run{NC}")
    print_cmd(f"curl -s -X POST {BASE_URL}/ingest/run")

    resp = requests.post(f"{BASE_URL}/ingest/run", timeout=10)
    print_response(resp.text)

    if resp.status_code == 409:
        print(f"{YELLOW}[SKIP]{NC} HTTP 409 Conflict — Folder đang bị khóa bởi job khác. 🔒")
        print(f"{YELLOW}=> Đây là tính năng Folder Lock hoạt động đúng! Hãy đợi job hiện tại xong.{NC}")
        sys.exit(0)
    elif resp.status_code not in (200, 202):
        print(f"{RED}[FAIL] HTTP {resp.status_code} — Lỗi không mong đợi.{NC}")
        sys.exit(1)

    try:
        job_id = resp.json().get("job_id", "")
    except (json.JSONDecodeError, ValueError):
        job_id = ""

    if not job_id:
        print(f"{RED}[FAIL] Không lấy được job_id từ response!{NC}")
        sys.exit(1)

    print(f"{GREEN}   ✓ job_id = {YELLOW}{job_id}{NC}")
    print(f"{DIM}   (HTTP {resp.status_code} — API trả về ngay lập tức < 500ms, xử lý chạy ngầm phía sau.){NC}")

    # ─────────────────────────────────────────────
    # BƯỚC 3: Polling Job Status
    # ─────────────────────────────────────────────
    print_section("3. POLLING TIẾN ĐỘ JOB")

    print(f"{BOLD}▶ Polling: GET /jobs/{job_id}{NC}")
    print_cmd(f"curl -s {BASE_URL}/jobs/{job_id}")
    print(f"{DIM}  (Script tự động gọi mỗi 2 giây — bạn không cần nhập job_id tay.){NC}\n")

    max_retries = 120  # 240 giây timeout
    attempt = 1
    job_res = {}
    status_val = ""

    while attempt <= max_retries:
        r = requests.get(f"{BASE_URL}/jobs/{job_id}", timeout=10)
        try:
            job_res = r.json()
        except (json.JSONDecodeError, ValueError):
            job_res = {}
        status_val = job_res.get("status", "")

        if status_val in ("succeeded", "failed"):
            break

        print(f"   → Attempt {attempt}: status = {CYAN}{status_val}{NC} ... chờ 2s")
        time.sleep(2)
        attempt += 1

    if attempt > max_retries:
        print(f"{RED}[FAIL] TIMEOUT: Job vẫn chạy sau 120 giây!{NC}")
        print(f"{RED}   => Ollama/Qdrant có thể đang quá tải hoặc chưa load xong model.{NC}")
        sys.exit(1)

    # ─────────────────────────────────────────────
    # BƯỚC 4: Hiện kết quả và giải thích
    # ─────────────────────────────────────────────
    print_section("4. KẾT QUẢ CUỐI CÙNG")

    print(f"{BOLD}▶ Response đầy đủ từ GET /jobs/{job_id}:{NC}")
    print_response(json.dumps(job_res, ensure_ascii=False))

    processed = job_res.get("docs_processed", 0)
    failed = job_res.get("docs_failed", 0)
    skipped = job_res.get("docs_skipped", 0)
    updated = job_res.get("docs_updated", 0)
    total = job_res.get("docs_total", 0)
    duration = job_res.get("duration_seconds", 0)

    print()
    print(f"{BOLD}▶ Giải thích từng trường:{NC}")
    print(f"   {YELLOW}docs_total{NC}     = {total}   → Tổng số file tìm thấy trong inbox")
    print(f"   {GREEN}docs_processed{NC} = {processed}   → File được nạp mới hoàn toàn (embed + upsert vào Qdrant)")
    print(f"   {CYAN}docs_skipped{NC}   = {skipped}   → File không đổi nội dung → bỏ qua (tiết kiệm tài nguyên)")
    print(f"   {MAGENTA}docs_updated{NC}   = {updated}   → File thay đổi nội dung → xóa vector cũ + nạp lại")
    print(f"   {RED}docs_failed{NC}    = {failed}   → File xử lý thất bại (lỗi embed, parse...)")
    print(f"   {DIM}duration_seconds{NC} = {duration}s")

    if status_val == "succeeded":
        print()
        print(f"{MAGENTA}{BOLD}✨ 🌟 🎊  CONGRATULATIONS!  🎊 🌟 ✨{NC}")
        print(f"{GREEN}{BOLD}✅ Job hoàn thành thành công!{NC}")
        print(f"{GREEN}   Processed: {processed} | Skipped: {skipped} | Updated: {updated} | Failed: {failed}{NC}")
        sys.exit(0)
    elif status_val == "failed":
        err_msg = job_res.get("error_message", "Unknown error")
        print()
        print(f"{RED}{BOLD}❌ Job thất bại!{NC}")
        print(f"{RED}   error_message: {err_msg}{NC}")
        print(f"{DIM}   => Kiểm tra docker logs fpt-worker để xem chi tiết traceback.{NC}")
        sys.exit(1)


if __name__ == "__main__":
    main()
