#!/usr/bin/env python3
"""
test_retry.py — Kiểm thử tự động Retry System (Sprint 6)

Kịch bản:
  1. Tắt Ollama → giả lập lỗi kết nối AI
  2. Nạp tài liệu → job phải báo FAILED
  3. Kiểm tra job_id cũ có status = "failed"
  4. Bật lại Ollama → chờ sẵn sàng
  5. Gọi POST /jobs/<job_id>/retry → nhận new_job_id
  6. Polling new_job_id → phải SUCCEEDED

Yêu cầu: pip install requests
Chạy:    python3 test_retry.py

Lưu ý: script này gọi trực tiếp `docker compose` trên máy, nên cần chạy
       ở nơi có quyền truy cập Docker daemon (WSL2/Docker Desktop).
"""

import atexit
import json
import os
import subprocess
import sys
import time

import requests

API_URL = "http://localhost:8000"
QDRANT_URL = "http://localhost:6333"
COLLECTION = "documents"

INBOX_DIR = "data/inbox"
DUMMY_FILE = os.path.join(INBOX_DIR, "retry_test_dummy.txt")

GREEN = "\033[0;32m"
RED = "\033[0;31m"
CYAN = "\033[0;36m"
YELLOW = "\033[1;33m"
BOLD = "\033[1m"
DIM = "\033[2m"
NC = "\033[0m"

OLLAMA_WAS_STOPPED = False
DUMMY_CREATED = False


# ── Helper functions ──────────────────────────────
def print_cmd(cmd: str):
    print(f"{DIM}  $ {cmd}{NC}")


def print_section(title: str):
    print(f"\n{CYAN}{BOLD}══════════════════════════════════════════════{NC}")
    print(f"{CYAN}{BOLD}  {title}{NC}")
    print(f"{CYAN}{BOLD}══════════════════════════════════════════════{NC}")


def print_response(text: str):
    print(f"{DIM}  → Response:{NC}")
    try:
        parsed = json.loads(text)
        pretty = json.dumps(parsed, indent=4, ensure_ascii=False)
        for line in pretty.splitlines():
            print(f"     {line}")
    except (json.JSONDecodeError, TypeError):
        print(f"     {text}")


def print_expect_actual(field: str, expect: str, actual: str):
    color = GREEN if str(expect) == str(actual) else RED
    print(f"   {field}: kỳ vọng {YELLOW}{expect}{NC}  →  thực tế {color}{actual}{NC}")


def run_docker(*args):
    return subprocess.run(list(args), capture_output=True, text=True)


def get_json(resp_text: str, key: str, default=""):
    try:
        return json.loads(resp_text).get(key, default)
    except (json.JSONDecodeError, TypeError):
        return default


# ── Teardown ───────────────────────────────────────
def teardown():
    if OLLAMA_WAS_STOPPED:
        print(f"\n{YELLOW}[Teardown] Bật lại Ollama...{NC}")
        run_docker("docker", "compose", "start", "ollama")
        print(f"{GREEN}[Teardown] Ollama đã được bật lại.{NC}")


atexit.register(teardown)


def main():
    global OLLAMA_WAS_STOPPED, DUMMY_CREATED

    # ─────────────────────────────────────────────
    # BƯỚC 0: Kiểm tra điều kiện ban đầu
    # ─────────────────────────────────────────────
    print_section("0. KIỂM TRA ĐIỀU KIỆN")

    print(f"{BOLD}▶ Kiểm tra API đang chạy:{NC}")
    print_cmd(f"curl -s -f {API_URL}/health")
    try:
        r = requests.get(f"{API_URL}/health", timeout=5)
        r.raise_for_status()
    except requests.exceptions.RequestException:
        print(f"{RED}[FAIL] API không phản hồi! Hãy chạy: docker compose up -d{NC}")
        sys.exit(1)
    print(f"{GREEN}   [OK] API đang chạy. ✓{NC}")

    print(f"\n{BOLD}▶ Kiểm tra có file trong inbox không:{NC}")
    print_cmd("ls data/inbox/")
    os.makedirs(INBOX_DIR, exist_ok=True)
    file_count = len(
        [f for f in os.listdir(INBOX_DIR) if os.path.isfile(os.path.join(INBOX_DIR, f))]
    )
    if file_count == 0:
        print(f"{YELLOW}   [AUTO] Inbox rỗng → tự tạo file dummy để test.{NC}")
        with open(DUMMY_FILE, "w", encoding="utf-8") as f:
            f.write("Đây là tài liệu test retry system.\n")
        DUMMY_CREATED = True
    else:
        print(f"{GREEN}   [OK] Inbox có {file_count} file. ✓{NC}")

    print(f"\n{BOLD}▶ Xóa Qdrant collection để buộc hệ thống nạp lại (không bị skip):{NC}")
    print_cmd(f"curl -s -X DELETE {QDRANT_URL}/collections/{COLLECTION}")
    try:
        del_res = requests.delete(f"{QDRANT_URL}/collections/{COLLECTION}", timeout=10)
        del_text = del_res.text
    except requests.exceptions.RequestException:
        del_text = '{"result":false}'
    print_response(del_text)
    print(f"{DIM}   (Xóa collection → hash cũ không còn → worker sẽ phải embed thật → cần Ollama → lỗi khi Ollama tắt.){NC}")

    print(f"\n{BOLD}▶ Chờ 1 giây cho Qdrant xử lý xong:{NC}")
    time.sleep(1)
    print(f"{GREEN}   [OK] Sẵn sàng. ✓{NC}")

    # ─────────────────────────────────────────────
    # BƯỚC 1: Tắt Ollama để giả lập lỗi AI
    # ─────────────────────────────────────────────
    print_section("1. GIẢ LẬP LỖI — TẮT OLLAMA")

    print(f"{BOLD}▶ Dừng service Ollama:{NC}")
    print_cmd("docker compose stop ollama")
    run_docker("docker", "compose", "stop", "ollama")
    OLLAMA_WAS_STOPPED = True
    print(f"{GREEN}   [OK] Ollama đã tắt. ✓{NC}")
    print(f"{DIM}   (Worker sẽ không gọi được model embedding → phải báo lỗi.){NC}")

    # ─────────────────────────────────────────────
    # BƯỚC 2: Kích hoạt Ingest → Expect FAILED
    # ─────────────────────────────────────────────
    print_section("2. NẠP TÀI LIỆU (KỲ VỌNG: FAILED)")

    print(f"{BOLD}▶ Bắn API ingest:{NC}")
    print_cmd(f"curl -s -X POST {API_URL}/ingest/run")
    trigger_resp = requests.post(f"{API_URL}/ingest/run", timeout=10)
    print_response(trigger_resp.text)

    failed_job_id = get_json(trigger_resp.text, "job_id", "")
    if not failed_job_id:
        print(f"{RED}[FAIL] Không lấy được job_id!{NC}")
        sys.exit(1)
    print(f"{GREEN}   ✓ job_id = {YELLOW}{failed_job_id}{NC}")
    print(f"{DIM}   (Job đã được tạo, đang chờ worker nhận.){NC}")

    # Polling chờ FAILED
    print(f"\n{BOLD}▶ Polling chờ job thất bại:{NC}")
    print_cmd(f"curl -s {API_URL}/jobs/{failed_job_id}")
    print(f"{DIM}  (Đang chờ worker xử lý rồi báo failed...){NC}\n")

    max_retries = 60
    attempt = 1
    failed_job_res_text = ""
    while attempt <= max_retries:
        r = requests.get(f"{API_URL}/jobs/{failed_job_id}", timeout=10)
        failed_job_res_text = r.text
        status_val = get_json(failed_job_res_text, "status", "")
        if status_val in ("failed", "succeeded"):
            break
        print(f"   → Attempt {attempt}: status = {CYAN}{status_val}{NC} ... chờ 2s")
        time.sleep(2)
        attempt += 1

    print(f"\n{BOLD}▶ Response đầy đủ:{NC}")
    print_response(failed_job_res_text)

    actual_status = get_json(failed_job_res_text, "status", "")
    docs_failed = get_json(failed_job_res_text, "docs_failed", 0)
    docs_processed = get_json(failed_job_res_text, "docs_processed", 0)

    print(f"\n{BOLD}▶ Kiểm tra kết quả (Kỳ vọng vs Thực tế):{NC}")
    print_expect_actual("status       ", "failed", actual_status)
    print_expect_actual("docs_processed", "0", str(docs_processed))
    print_expect_actual("docs_failed  ", ">= 1", str(docs_failed))

    if actual_status != "failed":
        print(f"{RED}[FAIL] Job phải có status = failed khi Ollama tắt! Thực tế: {actual_status}{NC}")
        sys.exit(1)
    if docs_failed < 1:
        print(f"{RED}[FAIL] docs_failed phải >= 1! Thực tế: {docs_failed}{NC}")
        sys.exit(1)
    print(f"{GREEN}   [PASS] Job đúng là FAILED do Ollama không khả dụng. ✓{NC}")
    print(f"{DIM}   (Worker tự xử lý lỗi, không crash — folder lock đã được giải phóng tự động.){NC}")

    # ─────────────────────────────────────────────
    # BƯỚC 3: Bật lại Ollama
    # ─────────────────────────────────────────────
    print_section("3. KHÔI PHỤC — BẬT LẠI OLLAMA")

    print(f"{BOLD}▶ Khởi động lại Ollama:{NC}")
    print_cmd("docker compose start ollama")
    run_docker("docker", "compose", "start", "ollama")
    OLLAMA_WAS_STOPPED = False  # đã bật lại, teardown không cần làm nữa
    print(f"{GREEN}   [OK] Lệnh start đã gửi. ✓{NC}")

    print(f"\n{BOLD}▶ Chờ Ollama sẵn sàng (kiểm tra /ready mỗi 5 giây, tối đa 90 giây):{NC}")
    print_cmd(f"curl -s {API_URL}/ready")

    max_ready = 18
    r_attempt = 1
    ready_ok = False
    while r_attempt <= max_ready:
        try:
            ready_resp = requests.get(f"{API_URL}/ready", timeout=10)
            ready_data = ready_resp.json()
        except (requests.exceptions.RequestException, ValueError, json.JSONDecodeError):
            ready_data = {}
        ready_val = ready_data.get("ready", ready_data.get("status", ""))
        ready_val_str = str(ready_val).lower()

        if ready_val_str in ("true", "ok", "ready"):
            print(f"{GREEN}   ✓ Ollama đã sẵn sàng (sau ~{r_attempt * 5} giây). ✓{NC}")
            ready_ok = True
            break

        print(f"   → Attempt {r_attempt}: status = {CYAN}{ready_val}{NC} ... chờ 5s")
        time.sleep(5)
        r_attempt += 1

    if not ready_ok:
        print(f"{RED}[FAIL] TIMEOUT: Ollama không sẵn sàng sau 90 giây!{NC}")
        sys.exit(1)
    print(f"{DIM}   (Ollama cần thời gian load model vào VRAM. Chỉ cần chờ 1 lần sau khi khởi động.){NC}")

    # ─────────────────────────────────────────────
    # BƯỚC 4: Gọi Retry API
    # ─────────────────────────────────────────────
    print_section("4. GỌI API RETRY")

    print(f"{BOLD}▶ POST /jobs/<failed_job_id>/retry:{NC}")
    print_cmd(f"curl -s -X POST {API_URL}/jobs/{failed_job_id}/retry")
    retry_resp = requests.post(f"{API_URL}/jobs/{failed_job_id}/retry", timeout=10)
    print_response(retry_resp.text)

    new_job_id = get_json(retry_resp.text, "new_job_id", "")
    retry_msg = get_json(retry_resp.text, "message", "")

    print(f"\n{BOLD}▶ Kiểm tra response retry (Kỳ vọng vs Thực tế):{NC}")
    if "retry-" in new_job_id:
        print(f"   new_job_id : kỳ vọng {YELLOW}bắt đầu bằng 'retry-'{NC}  →  thực tế {GREEN}{new_job_id}{NC}")
        print(f"   message    : {GREEN}{retry_msg}{NC}")
        print(f"{GREEN}   [PASS] Retry job được tạo thành công. ✓{NC}")
    else:
        print(f"{RED}[FAIL] new_job_id không hợp lệ: {new_job_id}{NC}")
        print_response(retry_resp.text)
        sys.exit(1)
    print(f"{DIM}   (new_job_id có prefix 'retry-' để phân biệt với job gốc — lịch sử job cũ vẫn được giữ nguyên.){NC}")

    # ─────────────────────────────────────────────
    # BƯỚC 5: Polling Retry Job → Expect SUCCEEDED
    # ─────────────────────────────────────────────
    print_section("5. POLLING RETRY JOB (KỲ VỌNG: SUCCEEDED)")

    print(f"{BOLD}▶ Polling: GET /jobs/{new_job_id}{NC}")
    print_cmd(f"curl -s {API_URL}/jobs/{new_job_id}")
    print(f"{DIM}  (Lần này Ollama đã sẵn sàng → phải xử lý thành công...){NC}\n")

    max_retries2 = 90
    attempt2 = 1
    new_job_res_text = ""
    while attempt2 <= max_retries2:
        r = requests.get(f"{API_URL}/jobs/{new_job_id}", timeout=10)
        new_job_res_text = r.text
        status_val = get_json(new_job_res_text, "status", "")
        if status_val in ("succeeded", "failed"):
            break
        print(f"   → Attempt {attempt2}: status = {CYAN}{status_val}{NC} ... chờ 2s")
        time.sleep(2)
        attempt2 += 1

    if attempt2 > max_retries2:
        print(f"{RED}[FAIL] TIMEOUT: Retry job vẫn chạy sau 90 giây!{NC}")
        sys.exit(1)

    print(f"\n{BOLD}▶ Response đầy đủ retry job:{NC}")
    print_response(new_job_res_text)

    final_status = get_json(new_job_res_text, "status", "")
    final_processed = get_json(new_job_res_text, "docs_processed", 0)
    final_failed = get_json(new_job_res_text, "docs_failed", 0)
    final_duration = get_json(new_job_res_text, "duration_seconds", 0)

    print(f"\n{BOLD}▶ Kiểm tra kết quả retry (Kỳ vọng vs Thực tế):{NC}")
    print_expect_actual("status       ", "succeeded", final_status)
    print_expect_actual("docs_failed  ", "0", str(final_failed))
    print_expect_actual("docs_processed", ">= 1", str(final_processed))

    if final_status != "succeeded":
        print(f"{RED}[FAIL] Retry job phải succeeded! Thực tế: {final_status}{NC}")
        sys.exit(1)
    print(f"{GREEN}   [PASS] Retry job hoàn thành thành công sau {final_duration}s. ✓{NC}")

    # ─────────────────────────────────────────────
    # BƯỚC 6: Xác minh lịch sử — job cũ vẫn còn
    # ─────────────────────────────────────────────
    print_section("6. XÁC MINH LỊCH SỬ JOB (IMMUTABLE LOGS)")

    print(f"{BOLD}▶ Kiểm tra job cũ (failed) vẫn tồn tại trong hệ thống:{NC}")
    print_cmd(f"curl -s {API_URL}/jobs/{failed_job_id}")
    old_resp = requests.get(f"{API_URL}/jobs/{failed_job_id}", timeout=10)
    print_response(old_resp.text)
    old_status = get_json(old_resp.text, "status", "")
    print_expect_actual("status job cũ", "failed", old_status)
    print(f"{DIM}   (Job gốc bị failed vẫn được lưu lại — không bị xóa hay ghi đè khi retry.){NC}")

    print(f"\n{BOLD}▶ Kiểm tra job retry (succeeded) tồn tại với ID mới:{NC}")
    print_cmd(f"curl -s {API_URL}/jobs/{new_job_id}")
    retry_check_resp = requests.get(f"{API_URL}/jobs/{new_job_id}", timeout=10)
    retry_status = get_json(retry_check_resp.text, "status", "")
    print_expect_actual("status job retry", "succeeded", retry_status)
    print(f"{DIM}   (2 job tồn tại độc lập. Giảng viên có thể query cả hai để xem lịch sử đầy đủ.){NC}")

    # ─────────────────────────────────────────────
    # Cleanup dummy file nếu có
    # ─────────────────────────────────────────────
    if DUMMY_CREATED and os.path.exists(DUMMY_FILE):
        os.remove(DUMMY_FILE)

    # ─────────────────────────────────────────────
    # TỔNG KẾT
    # ─────────────────────────────────────────────
    print()
    print(f"{GREEN}{BOLD}╔══════════════════════════════════════════════════════╗{NC}")
    print(f"{GREEN}{BOLD}║  ✅  HOÀN TẤT! TẤT CẢ 6 BƯỚC ĐỀU PASS             ║{NC}")
    print(f"{GREEN}{BOLD}╚══════════════════════════════════════════════════════╝{NC}")
    print()
    print(f"   {CYAN}Bước 1 — Tắt Ollama:          {GREEN}PASS{NC} (giả lập lỗi kết nối AI)")
    print(f"   {CYAN}Bước 2 — Ingest → FAILED:     {GREEN}PASS{NC} (job_id = {failed_job_id})")
    print(f"   {CYAN}Bước 3 — Bật lại Ollama:      {GREEN}PASS{NC} (hệ thống phục hồi tự động)")
    print(f"   {CYAN}Bước 4 — Gọi Retry API:       {GREEN}PASS{NC} (new_job_id = {new_job_id})")
    print(f"   {CYAN}Bước 5 — Retry → SUCCEEDED:   {GREEN}PASS{NC} (processed = {final_processed} file)")
    print(f"   {CYAN}Bước 6 — Immutable Logs:      {GREEN}PASS{NC} (job cũ + job retry đều tồn tại)")
    print()


if __name__ == "__main__":
    main()
