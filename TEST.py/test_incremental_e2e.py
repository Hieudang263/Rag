#!/usr/bin/env python3
"""
test_incremental_e2e.py
E2E INCREMENTAL INGESTION TEST SUITE (Task 2.5.2)
Lưu ý: Chỉ 1 người chạy script này tại 1 thời điểm!

Yêu cầu: pip install requests
Chạy:    python3 test_incremental_e2e.py
"""

import atexit
import json
import os
import shutil
import sys
import time

import requests

# ── Màu sắc terminal ──────────────────────────────
GREEN = "\033[0;32m"
RED = "\033[0;31m"
CYAN = "\033[0;36m"
YELLOW = "\033[1;33m"
BOLD = "\033[1m"
DIM = "\033[2m"
NC = "\033[0m"

BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000")
QDRANT_URL = os.environ.get("QDRANT_URL", "http://localhost:6333")

INBOX_DIR = "data/inbox"
BACKUP_DIR = "data/.inbox_backup"
TEST_FILE = os.path.join(INBOX_DIR, "incremental_test.txt")
COLLECTION_NAME = "documents"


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


def qdrant_filter_payload():
    return {
        "filter": {
            "must": [{"key": "source_file", "match": {"value": "incremental_test.txt"}}]
        }
    }


def delete_qdrant_vectors():
    try:
        requests.post(
            f"{QDRANT_URL}/collections/{COLLECTION_NAME}/points/delete",
            json=qdrant_filter_payload(),
            timeout=10,
        )
    except requests.exceptions.RequestException:
        pass


# ── Teardown ───────────────────────────────────────
def restore_inbox():
    print(f"\n{YELLOW}=== TEARDOWN: Trả lại hiện trạng hệ thống ==={NC}")
    if os.path.exists(TEST_FILE):
        os.remove(TEST_FILE)

    delete_qdrant_vectors()

    if os.path.isdir(BACKUP_DIR):
        for item in os.listdir(BACKUP_DIR):
            src = os.path.join(BACKUP_DIR, item)
            dst = os.path.join(INBOX_DIR, item)
            try:
                shutil.move(src, dst)
            except OSError:
                pass
        try:
            shutil.rmtree(BACKUP_DIR)
        except OSError:
            pass
        print(f"{GREEN}   [OK] Đã hoàn trả các file về {INBOX_DIR}.{NC}")


atexit.register(restore_inbox)


# ── Setup & cô lập môi trường ─────────────────────
def get_job_count(status: str) -> int:
    try:
        r = requests.get(f"{BASE_URL}/jobs", params={"status": status}, timeout=10)
        return r.json().get("total_count", 0)
    except (requests.exceptions.RequestException, ValueError, json.JSONDecodeError):
        return 0


def setup_env():
    print_section("0. SETUP & CÔ LẬP MÔI TRƯỜNG")

    if os.path.isdir(BACKUP_DIR) and os.listdir(BACKUP_DIR):
        print(f"{RED}[FATAL] Thư mục backup ({BACKUP_DIR}) đang chứa dữ liệu chưa được restore!{NC}")
        print(f"{RED}   => Có thể lần chạy trước bị crash. Hãy restore thủ công rồi chạy lại.{NC}")
        atexit.unregister(restore_inbox)  # tương đương 'trap - EXIT'
        sys.exit(1)

    print("   Kiểm tra các Job đang chạy... ", end="")
    running_jobs = get_job_count("running")
    queued_jobs = get_job_count("queued")

    if running_jobs != 0 or queued_jobs != 0:
        print(f"{RED}[FAIL] Đang có {running_jobs} job running và {queued_jobs} job queued!{NC}")
        print(f"{RED}   => Hãy đợi job của đồng đội xong rồi mới test.{NC}")
        sys.exit(1)
    print(f"{GREEN}[OK] Hệ thống rảnh rỗi.{NC}")

    os.makedirs(BACKUP_DIR, exist_ok=True)
    if os.path.isdir(INBOX_DIR):
        for item in os.listdir(INBOX_DIR):
            src = os.path.join(INBOX_DIR, item)
            if os.path.isfile(src):
                shutil.move(src, os.path.join(BACKUP_DIR, item))
    print(f"{GREEN}   [OK] Đã backup và làm trống {INBOX_DIR} để test cô lập.{NC}")

    delete_qdrant_vectors()
    time.sleep(1)
    print(f"{GREEN}   [OK] Đã dọn dẹp Qdrant vector cũ.{NC}")


def get_vector_count() -> int:
    try:
        r = requests.post(
            f"{QDRANT_URL}/collections/{COLLECTION_NAME}/points/count",
            json=qdrant_filter_payload(),
            timeout=10,
        )
        return r.json().get("result", {}).get("count", 0)
    except (requests.exceptions.RequestException, ValueError, json.JSONDecodeError):
        return 0


def run_ingest(attempt_name: str, expect_processed: int, expect_skipped: int, expect_updated: int):
    # ── BƯỚC 1: Bắn API Ingest ──────────────────────────────────────────
    print()
    print(f"{BOLD}▶ Bắn API: POST /ingest/run{NC}")
    print_cmd(f"curl -s -X POST {BASE_URL}/ingest/run")

    trigger_resp = requests.post(f"{BASE_URL}/ingest/run", timeout=10)
    print_response(trigger_resp.text)

    try:
        job_id = trigger_resp.json().get("job_id", "")
    except (ValueError, json.JSONDecodeError):
        job_id = ""

    if not job_id:
        print(f"{RED}[FAIL] Không lấy được job_id! Response: {trigger_resp.text}{NC}")
        sys.exit(1)
    print(f"   {GREEN}✓ job_id = {YELLOW}{job_id}{NC}")

    # ── BƯỚC 2: Polling cho đến khi xong ────────────────────────────────
    print()
    print(f"{BOLD}▶ Polling: GET /jobs/{job_id}{NC}")
    print_cmd(f"curl -s {BASE_URL}/jobs/{job_id}")
    print(f"{DIM}  (Đang chờ worker xử lý xong...){NC}")

    max_retries = 90
    attempt = 1
    job_res = {}
    status_val = ""

    while attempt <= max_retries:
        r = requests.get(f"{BASE_URL}/jobs/{job_id}", timeout=10)
        try:
            job_res = r.json()
        except (ValueError, json.JSONDecodeError):
            job_res = {}
        status_val = job_res.get("status", "")

        if status_val in ("succeeded", "failed"):
            print(f"{DIM}  → Response (lần poll cuối):{NC}")
            pretty = json.dumps(job_res, indent=4, ensure_ascii=False)
            for line in pretty.splitlines():
                print(f"     {line}")

            if status_val == "failed":
                err = job_res.get("error_message", "unknown")
                print(f"{RED}[FAIL] Job thất bại! error_message: {err}{NC}")
                sys.exit(1)
            break

        sys.stdout.write(f"\r{DIM}  → Attempt {attempt}: status = {status_val:<10}{NC}")
        sys.stdout.flush()
        time.sleep(1)
        attempt += 1

    print()  # xuống dòng sau vòng lặp \r

    if attempt > max_retries:
        print(f"{RED}[FAIL] TIMEOUT: Job vẫn chạy sau 90 giây! Ollama có thể đang quá tải.{NC}")
        sys.exit(1)

    # ── BƯỚC 3: Đọc metrics từ JSON ──────────────────────────────────────
    processed = job_res.get("docs_processed", 0)
    skipped = job_res.get("docs_skipped", 0)
    updated = job_res.get("docs_updated", 0)

    # ── BƯỚC 4: Assert & giải thích ──────────────────────────────────────
    print()
    print(f"{BOLD}▶ Kiểm tra kết quả (Kỳ vọng vs Thực tế):{NC}")
    print(f"   docs_processed : kỳ vọng {YELLOW}{expect_processed}{NC}  →  thực tế {YELLOW}{processed}{NC}")
    print(f"   docs_skipped   : kỳ vọng {YELLOW}{expect_skipped}{NC}  →  thực tế {YELLOW}{skipped}{NC}")
    print(f"   docs_updated   : kỳ vọng {YELLOW}{expect_updated}{NC}  →  thực tế {YELLOW}{updated}{NC}")

    if processed != expect_processed or skipped != expect_skipped or updated != expect_updated:
        print(f"{RED}[FAIL] Thống kê không khớp kỳ vọng!{NC}")
        print(f"{RED}   => Logic 3 nhánh (Skip/Update/Insert) chưa đúng!{NC}")
        sys.exit(1)
    print(f"{GREEN}   [PASS] Thống kê khớp hoàn toàn. ✓{NC}")


def main():
    print(f"{CYAN}======================================================{NC}")
    print(f"{CYAN} 🚀 E2E INCREMENTAL INGESTION TEST SUITE (Task 2.5.2) {NC}")
    print(f"{CYAN} Lưu ý: Chỉ 1 người chạy script này tại 1 thời điểm!  {NC}")
    print(f"{CYAN}======================================================{NC}")

    setup_env()

    # =============================================================
    # KỊCH BẢN 1: NẠP LẦN ĐẦU TIÊN
    # =============================================================
    print_section("KỊCH BẢN 1: NẠP LẦN ĐẦU TIÊN (Expect: Processed=1)")

    print(f"{BOLD}▶ Chuẩn bị file test:{NC}")
    print_cmd(f"echo 'Đây là file test dài.' > {TEST_FILE}  (+ 20 dòng nội dung dài...)")
    with open(TEST_FILE, "w", encoding="utf-8") as f:
        f.write("Đây là file test dài.\n")
        for i in range(1, 21):
            f.write(
                f"Dòng {i}: Thêm thật nhiều nội dung vào đây để vượt qua giới hạn "
                "chunk_size 500 ký tự. Càng dài càng tốt để chắc chắn nó bị cắt "
                "thành ít nhất 2 hoặc 3 chunks khác nhau.\n"
            )
    print(f"   {GREEN}✓ File đã tạo (dài > 500 chars → chắc chắn tạo nhiều chunk){NC}")

    run_ingest("Lần 1 - Nạp mới", 1, 0, 0)

    print()
    print(f"{BOLD}▶ Kiểm tra vector count trong Qdrant:{NC}")
    print_cmd(
        f"curl -s -X POST {QDRANT_URL}/collections/{COLLECTION_NAME}/points/count "
        "-H 'Content-Type: application/json' "
        "-d '{\"filter\": {\"must\": [{\"key\": \"source_file\", \"match\": {\"value\": \"incremental_test.txt\"}}]}}'"
    )
    count_1 = get_vector_count()
    print(f"   → Số vector của file này trong Qdrant: {YELLOW}{count_1}{NC}")
    if count_1 < 2:
        print(f"{RED}[FAIL] File dài phải tạo >= 2 chunks. Hiện chỉ có {count_1}.{NC}")
        sys.exit(1)
    print(f"{GREEN}   [PASS] Qdrant có {count_1} vector. ✓{NC}")
    print(f"{DIM}   (Mỗi chunk = 1 vector. File dài → nhiều chunk → nhiều vector như mong đợi.){NC}")

    # =============================================================
    # KỊCH BẢN 2: IDEMPOTENCY — nạp lại y nguyên
    # =============================================================
    print_section("KỊCH BẢN 2: IDEMPOTENCY — NẠP LẠI CÙNG NỘI DUNG (Expect: Skipped=1)")
    print(f"{DIM}   (File KHÔNG bị sửa. Hash sha256 vẫn như cũ → hệ thống phải phát hiện và bỏ qua.){NC}")

    run_ingest("Lần 2 - Nạp lại cùng nội dung", 0, 1, 0)

    print()
    print(f"{BOLD}▶ Kiểm tra vector count không thay đổi:{NC}")
    count_2 = get_vector_count()
    print(f"   → Vector count hiện tại: {YELLOW}{count_2}{NC}  (Trước đó: {YELLOW}{count_1}{NC})")
    if count_2 != count_1:
        print(f"{RED}[FAIL] Vector count thay đổi! Lẽ ra phải giữ nguyên = {count_1}{NC}")
        sys.exit(1)
    print(f"{GREEN}   [PASS] Vector count không đổi ({count_2} = {count_1}). ✓{NC}")
    print(f"{DIM}   (Toàn bộ bước embed + upsert đã bị skip → tiết kiệm 100% tài nguyên tính toán.){NC}")

    # =============================================================
    # KỊCH BẢN 3: UPDATE — sửa nội dung → xóa vector cũ, tạo mới
    # =============================================================
    print_section("KỊCH BẢN 3: UPDATE — SỬA NỘI DUNG FILE (Expect: Updated=1)")

    print(f"{BOLD}▶ Chuẩn bị: Làm ngắn file (nội dung thay đổi hoàn toàn):{NC}")
    print_cmd(f"echo 'File đã bị làm ngắn lại rất nhiều.' > {TEST_FILE}")
    time.sleep(2)  # Đảm bảo ghi file xong giữa WSL và Docker Volume
    with open(TEST_FILE, "w", encoding="utf-8") as f:
        f.write("File đã bị làm ngắn lại rất nhiều. Giờ chỉ còn đúng 1 chunk này thôi.\n")
    print(f"   {GREEN}✓ File đã viết lại (ngắn hơn → hash mới → phải detect UPDATE){NC}")

    run_ingest("Lần 3 - Nạp file bị cắt ngắn", 0, 0, 1)

    print()
    print(f"{BOLD}▶ Kiểm tra vector count giảm (vector cũ đã bị xóa, chỉ còn 1 chunk mới):{NC}")
    count_3 = get_vector_count()
    print(f"   → Vector count hiện tại: {YELLOW}{count_3}{NC}  (Trước đó: {YELLOW}{count_1}{NC})")
    if count_3 >= count_1:
        print(f"{RED}[FAIL] Qdrant count ({count_3}) >= count cũ ({count_1})!{NC}")
        print(f"{RED}   => Các chunk dư thừa chưa bị xóa. Code thiếu nhánh delete vectors cũ.{NC}")
        sys.exit(1)
    print(f"{GREEN}   [PASS] Vector count giảm từ {count_1} → {count_3} (vector cũ đã bị xóa). ✓{NC}")
    print(f"{DIM}   (Hệ thống: phát hiện hash mới → xóa toàn bộ vector cũ theo source_file → embed và upsert lại.){NC}")

    # =============================================================
    # TỔNG KẾT
    # =============================================================
    print()
    print(f"{GREEN}{BOLD}╔══════════════════════════════════════════════╗{NC}")
    print(f"{GREEN}{BOLD}║  ✅ HOÀN TẤT! TẤT CẢ 3 KỊCH BẢN ĐỀU PASS  ║{NC}")
    print(f"{GREEN}{BOLD}╚══════════════════════════════════════════════╝{NC}")
    print()
    print(f"   {CYAN}Kịch bản 1 — Nạp mới:     {GREEN}PASS{NC} (docs_processed=1, vector count={count_1})")
    print(f"   {CYAN}Kịch bản 2 — Idempotency: {GREEN}PASS{NC} (docs_skipped=1, vector count không đổi)")
    print(f"   {CYAN}Kịch bản 3 — Update:      {GREEN}PASS{NC} (docs_updated=1, vector count giảm {count_1}→{count_3})")
    print()
    # atexit restore_inbox() sẽ tự chạy sau đây


if __name__ == "__main__":
    main()
