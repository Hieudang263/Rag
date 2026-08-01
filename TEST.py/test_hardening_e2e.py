#!/usr/bin/env python3
"""
test_hardening_e2e.py
E2E HARDENING FEATURES TEST SUITE

Yêu cầu: pip install requests
Chạy:    python3 test_hardening_e2e.py

Lưu ý: script này gọi trực tiếp lệnh `docker` / `docker compose` trên máy,
       nên cần chạy ở nơi có quyền truy cập Docker daemon (WSL2/Docker Desktop).
"""

import atexit
import json
import os
import shutil
import subprocess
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

BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8000")
QDRANT_URL = os.environ.get("QDRANT_URL", "http://localhost:6333")
API_IMAGE = "hoibantron-document-ingestion-pipeline-with-monitoring-api"
WORKER_CONTAINER = "fpt-worker"

INBOX_DIR = "data/inbox"
BACKUP_DIR = "data/.inbox_backup"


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


def run_docker(*args, capture=True):
    """Chạy lệnh docker, trả về CompletedProcess."""
    return subprocess.run(
        list(args),
        capture_output=capture,
        text=True,
    )


def docker_logs(container: str, tail: int = 200) -> str:
    result = run_docker("docker", "logs", container, "--tail", str(tail))
    return (result.stdout or "") + (result.stderr or "")


# ── Teardown & setup ──────────────────────────────
def restore_inbox():
    print(f"\n{YELLOW}=== TEARDOWN: Trả lại hiện trạng hệ thống ==={NC}")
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
    run_docker("docker", "compose", "start", "ollama")


atexit.register(restore_inbox)


def get_job_count(status: str) -> int:
    try:
        r = requests.get(f"{BASE_URL}/jobs", params={"status": status}, timeout=10)
        return r.json().get("total_count", 0)
    except (requests.exceptions.RequestException, ValueError, json.JSONDecodeError):
        return 0


def setup_env():
    print_section("0. SETUP MÔI TRƯỜNG")

    if os.path.isdir(BACKUP_DIR) and os.listdir(BACKUP_DIR):
        print(f"{RED}[FATAL] Thư mục backup ({BACKUP_DIR}) đang chứa dữ liệu chưa được restore!{NC}")
        atexit.unregister(restore_inbox)  # tương đương 'trap - EXIT'
        sys.exit(1)

    print("   Kiểm tra các Job đang chạy... ", end="")
    running_jobs = get_job_count("running")
    queued_jobs = get_job_count("queued")

    if running_jobs != 0 or queued_jobs != 0:
        print(f"{RED}[FAIL] Đang có {running_jobs} job running và {queued_jobs} job queued! Hãy đợi rảnh rỗi.{NC}")
        sys.exit(1)
    print(f"{GREEN}[OK] Hệ thống rảnh rỗi.{NC}")

    os.makedirs(BACKUP_DIR, exist_ok=True)
    if os.path.isdir(INBOX_DIR):
        for item in os.listdir(INBOX_DIR):
            src = os.path.join(INBOX_DIR, item)
            if os.path.isfile(src):
                shutil.move(src, os.path.join(BACKUP_DIR, item))
    print(f"{GREEN}   [OK] Đã backup và làm trống {INBOX_DIR}.{NC}")


def wait_for_job(job_id: str):
    print(f"{DIM}  (Đang chờ worker xử lý xong...){NC}")
    max_retries = 180
    attempt = 1
    while attempt <= max_retries:
        try:
            r = requests.get(f"{BASE_URL}/jobs/{job_id}", timeout=10)
            job_res = r.json()
        except (requests.exceptions.RequestException, ValueError, json.JSONDecodeError):
            job_res = {}
        status_val = job_res.get("status", "")
        if status_val in ("succeeded", "failed"):
            return
        time.sleep(1)
        attempt += 1

    print(f"{RED}[FAIL] TIMEOUT: Job {job_id} chạy quá lâu!{NC}")
    sys.exit(1)


def main():
    print(f"{CYAN}======================================================{NC}")
    print(f"{CYAN} 🛡️ E2E HARDENING FEATURES TEST SUITE {NC}")
    print(f"{CYAN}======================================================{NC}")

    setup_env()

    # =============================================================
    # TEST 1: Config Validation (Fail-Fast)
    # =============================================================
    print_section("TEST 1: CONFIG VALIDATION (FAIL-FAST)")
    print(f"{BOLD}▶ Mô tả:{NC} Kiểm tra Fail-Fast. Cố tình nhập cấu hình vô lý (đoạn gối đầu lớn hơn độ dài đoạn cắt).")
    print(f"         {DIM}Kỳ vọng: Hệ thống từ chối khởi động và báo lỗi ngay lập tức để bảo vệ dữ liệu.{NC}")
    print_cmd(f"docker run --rm -e CHUNK_SIZE=100 -e CHUNK_OVERLAP=200 {API_IMAGE}")

    result = run_docker(
        "docker", "run", "--rm",
        "-e", "CHUNK_SIZE=100",
        "-e", "CHUNK_OVERLAP=200",
        API_IMAGE,
    )
    test1_log = (result.stdout or "") + (result.stderr or "")
    test1_exit = result.returncode

    if test1_exit == 0:
        print(f"{RED}[FAIL] Container đã khởi động thành công với cấu hình sai! Lẽ ra phải crash.{NC}")
        sys.exit(1)

    if "ValueError: chunk_overlap" in test1_log:
        print(f"   {GREEN}✓ PASSED: Bắt được lỗi 'ValueError: chunk_overlap... must be strictly less than' và crash thành công!{NC}")
    else:
        print(f"{RED}[FAIL] Container có crash nhưng không vì lỗi ValueError mong đợi.{NC}")
        print(test1_log)
        sys.exit(1)

    # =============================================================
    # TEST 2: Qdrant Payload Indexing
    # =============================================================
    print_section("TEST 2: QDRANT PAYLOAD INDEXING (AUTO MIGRATION)")
    print(f"{BOLD}▶ Mô tả:{NC} Kiểm tra tối ưu Database. Gửi 1 file để Ingest trên Qdrant trống.")
    print(f"         {DIM}Kỳ vọng: Code tự động tạo sổ mục lục (Payload Index) cho doc_id, content_hash để lần sau tìm kiếm/lọc trùng lặp mất 1 giây thay vì quét toàn bộ kho.{NC}")

    qdrant_test_file = os.path.join(INBOX_DIR, "qdrant_test.txt")
    with open(qdrant_test_file, "w", encoding="utf-8") as f:
        f.write(f"Test Qdrant {int(time.time())}\n")

    print_cmd(f"curl -s -X POST {BASE_URL}/ingest/run")
    job2_resp = requests.post(f"{BASE_URL}/ingest/run", timeout=10)
    try:
        job2_id = job2_resp.json().get("job_id", "")
    except (ValueError, json.JSONDecodeError):
        job2_id = ""

    if not job2_id:
        print(f"{RED}[FAIL] Không lấy được job_id! Response: {job2_resp.text}{NC}")
        sys.exit(1)
    print(f"   {YELLOW}→ Job ID: {job2_id}{NC}")

    wait_for_job(job2_id)

    print_cmd(f"curl -s {QDRANT_URL}/collections/documents | jq .result.payload_schema")
    try:
        r = requests.get(f"{QDRANT_URL}/collections/documents", timeout=10)
        schema = r.json().get("result", {}).get("payload_schema", {})
    except (requests.exceptions.RequestException, ValueError, json.JSONDecodeError):
        schema = {}

    if "doc_id" in schema and "content_hash" in schema and "source_file" in schema:
        print(f"   {GREEN}✓ PASSED: Cả 3 payload indexes (doc_id, content_hash, source_file) đều tồn tại!{NC}")
    else:
        print(f"{RED}[FAIL] Qdrant schema thiếu index!{NC}")
        sys.exit(1)

    os.remove(qdrant_test_file)

    # =============================================================
    # TEST 3: Log Context UUID Tracking
    # =============================================================
    print_section("TEST 3: LOG CONTEXT UUID TRACKING")
    print(f"{BOLD}▶ Mô tả:{NC} Kiểm tra Truy vết Log. Đọc nhật ký (log) của Worker trong lúc xử lý file ở Test 2.")
    print(f"         {DIM}Kỳ vọng: Hệ thống tự động đóng dấu mã vận đơn (UUID) lên mọi dòng log để dễ dàng dò lỗi sau này.{NC}")

    marker = f"[job_id: {job2_id}]"
    print_cmd(f"docker logs {WORKER_CONTAINER} --tail 200 | grep '{marker}'")
    all_logs = docker_logs(WORKER_CONTAINER, tail=200)
    matched_lines = [line for line in all_logs.splitlines() if marker in line]

    if matched_lines:
        print(f"   {GREEN}✓ PASSED: Tìm thấy {len(matched_lines)} dòng log có đính kèm UUID {marker}.{NC}")
        print(f"{DIM}  (Ví dụ:){NC}")
        print(f"     {matched_lines[-1]}")
    else:
        print(f"{RED}[FAIL] Không tìm thấy UUID nào trong worker log!{NC}")
        sys.exit(1)

    # =============================================================
    # TEST 4: Tenacity Auto-Recovery
    # =============================================================
    print_section("TEST 4: TENACITY AUTO-RECOVERY (OLLAMA CRASH)")
    print(f"{BOLD}▶ Mô tả:{NC} Kiểm tra Cứu hộ Tenacity. Tắt mạng AI (Ollama), nạp file, đợi 15s rồi bật lại AI.")
    print(f"         {DIM}Kỳ vọng: Worker không bị chết đứng, mà kiên nhẫn ghi log 'Retrying...' và tự động chạy tiếp thành công khi có mạng lại.{NC}")

    print(f"\n{DIM}  1. Tắt Ollama AI Server...{NC}")
    run_docker("docker", "compose", "stop", "ollama")

    print(f"{DIM}  2. Kích hoạt Ingest Task...{NC}")
    tenacity_test_file = os.path.join(INBOX_DIR, "tenacity_test.txt")
    with open(tenacity_test_file, "w", encoding="utf-8") as f:
        f.write(f"Test Tenacity {int(time.time())}\n")

    job4_resp = requests.post(f"{BASE_URL}/ingest/run", timeout=10)
    try:
        job4_id = job4_resp.json().get("job_id", "")
    except (ValueError, json.JSONDecodeError):
        job4_id = ""

    if not job4_id:
        print(f"{RED}[FAIL] Không tạo được Job. Response: {job4_resp.text}{NC}")
        sys.exit(1)
    print(f"   {YELLOW}→ Job ID: {job4_id}{NC}")

    print(f"{DIM}  3. Chờ worker cố gắng kết nối và trigger Tenacity Retry (15s)...{NC}")
    time.sleep(15)

    print_cmd(f"docker logs {WORKER_CONTAINER} | grep -i 'retrying'")
    all_logs = docker_logs(WORKER_CONTAINER, tail=300)
    retry_logs = [
        line for line in all_logs.splitlines()
        if job4_id in line and "retrying" in line.lower()
    ]

    if retry_logs:
        print(f"   {GREEN}✓ PASSED: Bắt được tín hiệu 'retrying' từ Tenacity! Worker đang nhẫn nại chờ...{NC}")
    else:
        print(f"{RED}[FAIL] Hệ thống không log ra 'retrying'. Có thể job đã failed hoặc timeout sai.{NC}")
        sys.exit(1)

    print(f"\n{DIM}  4. Bật lại Ollama...{NC}")
    run_docker("docker", "compose", "start", "ollama")

    wait_for_job(job4_id)
    try:
        r = requests.get(f"{BASE_URL}/jobs/{job4_id}", timeout=10)
        final_status = r.json().get("status", "")
    except (requests.exceptions.RequestException, ValueError, json.JSONDecodeError):
        final_status = ""

    if final_status == "succeeded":
        print(f"   {GREEN}✓ PASSED: Job {job4_id} đã hoàn thành xuất sắc (succeeded) sau khi mạng phục hồi!{NC}")
    else:
        print(f"{RED}[FAIL] Job kết thúc với status = {final_status} thay vì succeeded!{NC}")
        sys.exit(1)

    os.remove(tenacity_test_file)

    print()
    print(f"{GREEN}{BOLD}╔══════════════════════════════════════════════╗{NC}")
    print(f"{GREEN}{BOLD}║  ✅ HOÀN TẤT! TẤT CẢ 4 KỊCH BẢN ĐỀU PASS  ║{NC}")
    print(f"{GREEN}{BOLD}╚══════════════════════════════════════════════╝{NC}")
    print()


if __name__ == "__main__":
    main()
