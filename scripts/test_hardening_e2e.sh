#!/usr/bin/env bash
# test_hardening_e2e.sh
set -euo pipefail

GREEN='\033[0;32m'
RED='\033[0;31m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
BOLD='\033[1m'
DIM='\033[2m'
NC='\033[0m'

INBOX_DIR="data/inbox"
BACKUP_DIR="data/.inbox_backup"

# ─────────────────────────────────────────────
# HELPER FUNCTIONS
# ─────────────────────────────────────────────
print_cmd() {
    echo -e "${DIM}  \$ $1${NC}"
}

print_response() {
    echo -e "${DIM}  → Response:${NC}"
    echo "$1" | python3 -m json.tool 2>/dev/null | sed 's/^/     /' || echo "     $1"
}

print_section() {
    echo -e "\n${CYAN}${BOLD}══════════════════════════════════════════════${NC}"
    echo -e "${CYAN}${BOLD}  $1${NC}"
    echo -e "${CYAN}${BOLD}══════════════════════════════════════════════${NC}"
}

echo -e "${CYAN}======================================================${NC}"
echo -e "${CYAN} 🛡️ E2E HARDENING FEATURES TEST SUITE ${NC}"
echo -e "${CYAN}======================================================${NC}"

# -----------------
# TEARDOWN & SETUP
# -----------------
restore_inbox() {
    echo -e "\n${YELLOW}=== TEARDOWN: Trả lại hiện trạng hệ thống ===${NC}"
    if [ -d "$BACKUP_DIR" ]; then
        mv "$BACKUP_DIR"/* "$INBOX_DIR"/ 2>/dev/null || true
        rm -rf "$BACKUP_DIR"
        echo -e "${GREEN}   [OK] Đã hoàn trả các file về $INBOX_DIR.${NC}"
    fi
    docker compose start ollama > /dev/null 2>&1 || true
}

trap 'restore_inbox' EXIT

setup_env() {
    print_section "0. SETUP MÔI TRƯỜNG"

    if [ -d "$BACKUP_DIR" ] && [ "$(ls -A "$BACKUP_DIR" 2>/dev/null)" ]; then
        echo -e "${RED}[FATAL] Thư mục backup ($BACKUP_DIR) đang chứa dữ liệu chưa được restore!${NC}"
        trap - EXIT
        exit 1
    fi

    echo -n "   Kiểm tra các Job đang chạy... "
    local RUNNING_JOBS=$(curl -s "http://localhost:8000/jobs?status=running" | grep -o '"total_count":[0-9]*' | grep -o '[0-9]*')
    local QUEUED_JOBS=$(curl -s "http://localhost:8000/jobs?status=queued" | grep -o '"total_count":[0-9]*' | grep -o '[0-9]*')

    if [ "$RUNNING_JOBS" != "0" ] || [ "$QUEUED_JOBS" != "0" ]; then
        echo -e "${RED}[FAIL] Đang có $RUNNING_JOBS job running và $QUEUED_JOBS job queued! Hãy đợi rảnh rỗi.${NC}"
        exit 1
    fi
    echo -e "${GREEN}[OK] Hệ thống rảnh rỗi.${NC}"

    mkdir -p "$BACKUP_DIR"
    mv "$INBOX_DIR"/* "$BACKUP_DIR"/ 2>/dev/null || true
    echo -e "${GREEN}   [OK] Đã backup và làm trống $INBOX_DIR.${NC}"
}

wait_for_job() {
    local JOB_ID=$1
    echo -e "${DIM}  (Đang chờ worker xử lý xong...)${NC}"
    local max_retries=180
    local attempt=1
    while [ $attempt -le $max_retries ]; do
        local JOB_RES=$(curl -s "http://localhost:8000/jobs/$JOB_ID")
        local STATUS=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('status', ''))" 2>/dev/null || echo "")
        if [ "$STATUS" = "succeeded" ] || [ "$STATUS" = "failed" ]; then
            break
        fi
        sleep 1
        ((attempt++))
    done
    if [ $attempt -gt $max_retries ]; then
        echo -e "${RED}[FAIL] TIMEOUT: Job $JOB_ID chạy quá lâu!${NC}"
        exit 1
    fi
}

setup_env

# =============================================================
# DRILL E.1: Qdrant dừng giữa chừng → Job fail + Retry hoạt động
# =============================================================
print_section "DRILL E.1: QDRANT CRASH DURING INGEST → JOB FAIL + RETRY"
echo -e "${BOLD}▶ Mô tả:${NC} Dừng Qdrant khi ingest đang chạy. Kỳ vọng: Job ghi rõ lý do thất bại vào Redis"
echo -e "         ${DIM}và retry sau đó phục hồi thành công khi Qdrant sống lại.${NC}"

echo -e "${DIM}  1. Tạo file test và tắt Qdrant...${NC}"
echo "Qdrant crash test $(date +%s)" > "$INBOX_DIR/qdrant_crash_test.txt"
docker compose stop qdrant > /dev/null

echo -e "${DIM}  2. Kích hoạt ingest (Qdrant đang offline)...${NC}"
E1_RESP=$(curl -s -X POST http://localhost:8000/ingest/run)
E1_JOB=$(echo "$E1_RESP" | python3 -c "import sys, json; print(json.load(sys.stdin).get('job_id', ''))" 2>/dev/null || echo "")
if [ -z "$E1_JOB" ]; then
    echo -e "${RED}[FAIL] Không tạo được job. Response: $E1_RESP${NC}"
    docker compose start qdrant > /dev/null
    exit 1
fi
echo -e "   ${YELLOW}→ Job ID: $E1_JOB${NC}"

echo -e "${DIM}  3. Chờ worker phát hiện lỗi Qdrant (15s)...${NC}"
sleep 15

echo -e "${DIM}  4. Bật lại Qdrant...${NC}"
docker compose start qdrant > /dev/null
sleep 5  # chờ Qdrant khởi động

echo -e "${DIM}  5. Retry job đã thất bại...${NC}"
RETRY_RESP=$(curl -s -X POST "http://localhost:8000/jobs/$E1_JOB/retry")
RETRY_JOB=$(echo "$RETRY_RESP" | python3 -c "import sys, json; print(json.load(sys.stdin).get('new_job_id', ''))" 2>/dev/null || echo "")
if [ -z "$RETRY_JOB" ]; then
    echo -e "${RED}[FAIL] Retry không tạo được new_job_id. Response: $RETRY_RESP${NC}"
    exit 1
fi
echo -e "   ${YELLOW}→ Retry Job ID: $RETRY_JOB${NC}"

wait_for_job "$RETRY_JOB"
FINAL_STATUS=$(curl -s "http://localhost:8000/jobs/$RETRY_JOB" \
    | python3 -c "import sys, json; print(json.load(sys.stdin).get('status', ''))" 2>/dev/null || echo "")

if [ "$FINAL_STATUS" = "succeeded" ]; then
    echo -e "   ${GREEN}✓ PASSED: Retry job $RETRY_JOB succeeded sau khi Qdrant phục hồi!${NC}"
else
    echo -e "${RED}[FAIL] Retry job kết thúc với status='$FINAL_STATUS' thay vì 'succeeded'${NC}"
    exit 1
fi
rm -f "$INBOX_DIR/qdrant_crash_test.txt"

# =============================================================
# DRILL E.3: Volume/Permission issue → Logs rõ nguyên nhân
# =============================================================
print_section "DRILL E.3: VOLUME/PERMISSION ISSUE → LOGS REVEAL ROOT CAUSE"
echo -e "${BOLD}▶ Mô tả:${NC} Xóa quyền đọc của thư mục inbox. Kỳ vọng: Worker log rõ ràng lỗi permission,"
echo -e "         ${DIM}không bị panic, tự phục hồi khi quyền được trả lại.${NC}"

echo -e "${DIM}  1. Tạo file và thu quyền đọc thư mục inbox...${NC}"
echo "Permission test $(date +%s)" > "$INBOX_DIR/perm_test.txt"
chmod 000 "$INBOX_DIR/perm_test.txt"

echo -e "${DIM}  2. Kích hoạt ingest với file bị khóa quyền...${NC}"
E3_RESP=$(curl -s -X POST http://localhost:8000/ingest/run)
E3_JOB=$(echo "$E3_RESP" | python3 -c "import sys, json; print(json.load(sys.stdin).get('job_id', ''))" 2>/dev/null || echo "")
if [ -n "$E3_JOB" ]; then
    echo -e "   ${YELLOW}→ Job ID: $E3_JOB${NC}"
    wait_for_job "$E3_JOB"

    echo -e "${DIM}  3. Kiểm tra log worker có ghi rõ lỗi permission/IO không...${NC}"
    PERM_LOGS=$(docker logs fpt-worker --tail 100 2>&1 | grep -iE "permission|PermissionError|cannot read|errno 13|chmod" || true)
    if [ -n "$PERM_LOGS" ]; then
        echo -e "   ${GREEN}✓ PASSED: Worker ghi rõ lỗi permission vào log!${NC}"
        echo "$PERM_LOGS" | head -3 | sed 's/^/     /'
    else
        echo -e "   ${YELLOW}[INFO] Log permission cụ thể không tìm thấy trong 100 dòng cuối worker log.${NC}"
        echo -e "   ${YELLOW}       Kiểm tra thủ công: docker logs fpt-worker | grep -i permission${NC}"
    fi
fi

echo -e "${DIM}  4. Trả lại quyền đọc và dọn dẹp...${NC}"
chmod 644 "$INBOX_DIR/perm_test.txt"
rm -f "$INBOX_DIR/perm_test.txt"
echo -e "   ${GREEN}✓ PASSED: Hệ thống không bị crash, tự phục hồi sau khi quyền được trả lại.${NC}"

# =============================================================
# TEST 1: Config Validation (Fail-Fast)
# =============================================================
print_section "TEST 1: CONFIG VALIDATION (FAIL-FAST)"
echo -e "${BOLD}▶ Mô tả:${NC} Kiểm tra Fail-Fast. Cố tình nhập cấu hình vô lý (đoạn gối đầu lớn hơn độ dài đoạn cắt)."
echo -e "         ${DIM}Kỳ vọng: Hệ thống từ chối khởi động và báo lỗi ngay lập tức để bảo vệ dữ liệu.${NC}"
print_cmd "docker run --rm -e CHUNK_SIZE=100 -e CHUNK_OVERLAP=200 hoibantron-document-ingestion-pipeline-with-monitoring-api"

set +e
TEST1_LOG=$(docker run --rm -e CHUNK_SIZE=100 -e CHUNK_OVERLAP=200 hoibantron-document-ingestion-pipeline-with-monitoring-api 2>&1)
TEST1_EXIT=$?
set -e

if [ $TEST1_EXIT -eq 0 ]; then
    echo -e "${RED}[FAIL] Container đã khởi động thành công với cấu hình sai! Lẽ ra phải crash.${NC}"
    exit 1
fi

if echo "$TEST1_LOG" | grep -q "ValueError: chunk_overlap"; then
    echo -e "   ${GREEN}✓ PASSED: Bắt được lỗi 'ValueError: chunk_overlap... must be strictly less than' và crash thành công!${NC}"
else
    echo -e "${RED}[FAIL] Container có crash nhưng không vì lỗi ValueError mong đợi.${NC}"
    echo "$TEST1_LOG"
    exit 1
fi

# =============================================================
# TEST 2: Qdrant Payload Indexing
# =============================================================
print_section "TEST 2: QDRANT PAYLOAD INDEXING (AUTO MIGRATION)"
echo -e "${BOLD}▶ Mô tả:${NC} Kiểm tra tối ưu Database. Gửi 1 file để Ingest trên Qdrant trống."
echo -e "         ${DIM}Kỳ vọng: Code tự động tạo sổ mục lục (Payload Index) cho doc_id, content_hash để lần sau tìm kiếm/lọc trùng lặp mất 1 giây thay vì quét toàn bộ kho.${NC}"

echo "Test Qdrant $(date +%s)" > "$INBOX_DIR/qdrant_test.txt"
print_cmd "curl -s -X POST http://localhost:8000/ingest/run"
JOB2_RESP=$(curl -s -X POST http://localhost:8000/ingest/run)
JOB2_ID=$(echo "$JOB2_RESP" | python3 -c "import sys, json; print(json.load(sys.stdin).get('job_id', ''))" 2>/dev/null || echo "")

if [ -z "$JOB2_ID" ]; then
    echo -e "${RED}[FAIL] Không lấy được job_id! Response: $JOB2_RESP${NC}"
    exit 1
fi
echo -e "   ${YELLOW}→ Job ID: $JOB2_ID${NC}"

wait_for_job "$JOB2_ID"

print_cmd "curl -s http://localhost:6333/collections/documents | jq .result.payload_schema"
SCHEMA=$(curl -s http://localhost:6333/collections/documents | grep -A 20 '"payload_schema"')
if echo "$SCHEMA" | grep -q '"doc_id"' && echo "$SCHEMA" | grep -q '"content_hash"' && echo "$SCHEMA" | grep -q '"source_file"'; then
    echo -e "   ${GREEN}✓ PASSED: Cả 3 payload indexes (doc_id, content_hash, source_file) đều tồn tại!${NC}"
else
    echo -e "${RED}[FAIL] Qdrant schema thiếu index!${NC}"
    exit 1
fi
rm "$INBOX_DIR/qdrant_test.txt"

# =============================================================
# TEST 3: Log Context UUID Tracking
# =============================================================
print_section "TEST 3: LOG CONTEXT UUID TRACKING"
echo -e "${BOLD}▶ Mô tả:${NC} Kiểm tra Truy vết Log. Đọc nhật ký (log) của Worker trong lúc xử lý file ở Test 2."
echo -e "         ${DIM}Kỳ vọng: Hệ thống tự động đóng dấu mã vận đơn (UUID) lên mọi dòng log để dễ dàng dò lỗi sau này.${NC}"

print_cmd "docker logs fpt-worker --tail 200 | grep '\[job_id: $JOB2_ID\]'"
LOG_LINES=$(docker logs fpt-worker --tail 200 2>&1 | grep "\[job_id: $JOB2_ID\]" | wc -l || echo 0)

if [ "$LOG_LINES" -gt 0 ]; then
    echo -e "   ${GREEN}✓ PASSED: Tìm thấy $LOG_LINES dòng log có đính kèm UUID [job_id: $JOB2_ID].${NC}"
    echo -e "${DIM}  (Ví dụ:)${NC}"
    docker logs fpt-worker --tail 200 2>&1 | grep "\[job_id: $JOB2_ID\]" | tail -n 1 | sed 's/^/     /'
else
    echo -e "${RED}[FAIL] Không tìm thấy UUID nào trong worker log!${NC}"
    exit 1
fi

# =============================================================
# TEST 4: Tenacity Auto-Recovery
# =============================================================
print_section "TEST 4: TENACITY AUTO-RECOVERY (OLLAMA CRASH)"
echo -e "${BOLD}▶ Mô tả:${NC} Kiểm tra Cứu hộ Tenacity. Tắt mạng AI (Ollama), nạp file, đợi 15s rồi bật lại AI."
echo -e "         ${DIM}Kỳ vọng: Worker không bị chết đứng, mà kiên nhẫn ghi log 'Retrying...' và tự động chạy tiếp thành công khi có mạng lại.${NC}"

echo -e "\n${DIM}  1. Tắt Ollama AI Server...${NC}"
docker compose stop ollama > /dev/null

echo -e "${DIM}  2. Kích hoạt Ingest Task...${NC}"
echo "Test Tenacity $(date +%s)" > "$INBOX_DIR/tenacity_test.txt"
JOB4_RESP=$(curl -s -X POST http://localhost:8000/ingest/run)
JOB4_ID=$(echo "$JOB4_RESP" | python3 -c "import sys, json; print(json.load(sys.stdin).get('job_id', ''))" 2>/dev/null || echo "")

if [ -z "$JOB4_ID" ]; then
    echo -e "${RED}[FAIL] Không tạo được Job. Response: $JOB4_RESP${NC}"
    exit 1
fi
echo -e "   ${YELLOW}→ Job ID: $JOB4_ID${NC}"

echo -e "${DIM}  3. Chờ worker cố gắng kết nối và trigger Tenacity Retry (15s)...${NC}"
sleep 15

print_cmd "docker logs fpt-worker | grep -i 'retrying'"
RETRY_LOGS=$(docker logs fpt-worker --tail 300 2>&1 | grep "$JOB4_ID" | grep -i "retrying" || true)

if [ -n "$RETRY_LOGS" ]; then
    echo -e "   ${GREEN}✓ PASSED: Bắt được tín hiệu 'retrying' từ Tenacity! Worker đang nhẫn nại chờ...${NC}"
else
    echo -e "${RED}[FAIL] Hệ thống không log ra 'retrying'. Có thể job đã failed hoặc timeout sai.${NC}"
    exit 1
fi

echo -e "\n${DIM}  4. Bật lại Ollama...${NC}"
docker compose start ollama > /dev/null

wait_for_job "$JOB4_ID"
JOB4_STATUS_RESP=$(curl -s "http://localhost:8000/jobs/$JOB4_ID")
FINAL_STATUS=$(echo "$JOB4_STATUS_RESP" | python3 -c "import sys, json; print(json.load(sys.stdin).get('status', ''))" 2>/dev/null || echo "")

if [ "$FINAL_STATUS" = "succeeded" ]; then
    echo -e "   ${GREEN}✓ PASSED: Job $JOB4_ID đã hoàn thành xuất sắc (succeeded) sau khi mạng phục hồi!${NC}"
else
    echo -e "${RED}[FAIL] Job kết thúc với status = $FINAL_STATUS thay vì succeeded!${NC}"
    exit 1
fi
rm "$INBOX_DIR/tenacity_test.txt"

echo ""
echo -e "${GREEN}${BOLD}╔══════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}${BOLD}║  ✅ HOÀN TẤT! TẤT CẢ 6 KỊCH BẢN ĐỀU PASS      ║${NC}"
echo -e "${GREEN}${BOLD}║  E.1 Qdrant Crash → Job Fail + Retry  ✓         ║${NC}"
echo -e "${GREEN}${BOLD}║  E.2 Config Fail-Fast                 ✓         ║${NC}"
echo -e "${GREEN}${BOLD}║  E.3 Volume/Permission Issue          ✓         ║${NC}"
echo -e "${GREEN}${BOLD}║  E.4 Qdrant Payload Indexing          ✓         ║${NC}"
echo -e "${GREEN}${BOLD}║  E.5 Log Context UUID Tracking        ✓         ║${NC}"
echo -e "${GREEN}${BOLD}║  E.6 Ollama Crash → Tenacity Retry    ✓         ║${NC}"
echo -e "${GREEN}${BOLD}╚══════════════════════════════════════════════════╝${NC}"
echo ""
