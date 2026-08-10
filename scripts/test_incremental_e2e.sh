#!/usr/bin/env bash
set -euo pipefail

GREEN='\033[0;32m'
RED='\033[0;31m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
MAGENTA='\033[0;35m'
BOLD='\033[1m'
DIM='\033[2m'
NC='\033[0m'

INBOX_DIR="data/inbox"
BACKUP_DIR="data/.inbox_backup"
TEST_FILE="$INBOX_DIR/incremental_test.txt"
COLLECTION_NAME="documents"

# ─────────────────────────────────────────────
# HELPER: In lệnh đang chạy giống terminal thật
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
echo -e "${CYAN} 🚀 E2E INCREMENTAL INGESTION TEST SUITE (Task 2.5.2) ${NC}"
echo -e "${CYAN} Lưu ý: Chỉ 1 người chạy script này tại 1 thời điểm!  ${NC}"
echo -e "${CYAN}======================================================${NC}"

# -----------------
# HÀM BẢO VỆ DỮ LIỆU & TEARDOWN
# -----------------
restore_inbox() {
    echo -e "\n${YELLOW}=== TEARDOWN: Trả lại hiện trạng hệ thống ===${NC}"
    rm -f "$TEST_FILE"

    curl -s -X POST "http://localhost:6333/collections/$COLLECTION_NAME/points/delete" \
      -H 'Content-Type: application/json' \
      -d '{"filter": {"must": [{"key": "source_file", "match": {"value": "incremental_test.txt"}}]}}' > /dev/null

    if [ -d "$BACKUP_DIR" ]; then
        mv "$BACKUP_DIR"/* "$INBOX_DIR"/ 2>/dev/null || true
        rm -rf "$BACKUP_DIR"
        echo -e "${GREEN}   [OK] Đã hoàn trả các file về $INBOX_DIR.${NC}"
    fi
}

trap 'restore_inbox' EXIT

# -----------------
# HÀM SETUP & CÔ LẬP
# -----------------
setup_env() {
    print_section "0. SETUP & CÔ LẬP MÔI TRƯỜNG"

    if [ -d "$BACKUP_DIR" ] && [ "$(ls -A "$BACKUP_DIR" 2>/dev/null)" ]; then
        echo -e "${RED}[FATAL] Thư mục backup ($BACKUP_DIR) đang chứa dữ liệu chưa được restore!${NC}"
        echo -e "${RED}   => Có thể lần chạy trước bị crash. Hãy restore thủ công rồi chạy lại.${NC}"
        trap - EXIT
        exit 1
    fi

    echo -n "   Kiểm tra các Job đang chạy... "
    local RUNNING_JOBS=$(curl -s "http://localhost:8000/jobs?status=running" | grep -o '"total_count":[0-9]*' | grep -o '[0-9]*')
    local QUEUED_JOBS=$(curl -s "http://localhost:8000/jobs?status=queued" | grep -o '"total_count":[0-9]*' | grep -o '[0-9]*')

    if [ "$RUNNING_JOBS" != "0" ] || [ "$QUEUED_JOBS" != "0" ]; then
        echo -e "${RED}[FAIL] Đang có $RUNNING_JOBS job running và $QUEUED_JOBS job queued!${NC}"
        echo -e "${RED}   => Hãy đợi job của đồng đội xong rồi mới test.${NC}"
        exit 1
    fi
    echo -e "${GREEN}[OK] Hệ thống rảnh rỗi.${NC}"

    mkdir -p "$BACKUP_DIR"
    mv "$INBOX_DIR"/* "$BACKUP_DIR"/ 2>/dev/null || true
    echo -e "${GREEN}   [OK] Đã backup và làm trống $INBOX_DIR để test cô lập.${NC}"

    curl -s -X POST "http://localhost:6333/collections/$COLLECTION_NAME/points/delete" \
      -H 'Content-Type: application/json' \
      -d '{"filter": {"must": [{"key": "source_file", "match": {"value": "incremental_test.txt"}}]}}' > /dev/null
    sleep 1
    echo -e "${GREEN}   [OK] Đã dọn dẹp Qdrant vector cũ.${NC}"
}

get_vector_count() {
    local res=$(curl -s -X POST "http://localhost:6333/collections/$COLLECTION_NAME/points/count" \
      -H 'Content-Type: application/json' \
      -d '{"filter": {"must": [{"key": "source_file", "match": {"value": "incremental_test.txt"}}]}}')
    echo "$res" | grep -o '"count":[^,}]*' | grep -o '[0-9]*' || echo "0"
}

run_ingest() {
    local attempt_name="$1"
    local expect_processed="$2"
    local expect_skipped="$3"
    local expect_updated="$4"

    # ── BƯỚC 1: Bắn API Ingest ──────────────────────────────────────────────
    echo ""
    echo -e "${BOLD}▶ Bắn API: POST /ingest/run${NC}"
    print_cmd "curl -s -X POST http://localhost:8000/ingest/run"

    local TRIGGER_RES=$(curl -s -X POST http://localhost:8000/ingest/run)
    print_response "$TRIGGER_RES"

    local JOB_ID=$(echo "$TRIGGER_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('job_id', ''))" 2>/dev/null || echo "")
    if [ -z "$JOB_ID" ]; then
        echo -e "${RED}[FAIL] Không lấy được job_id! Response: $TRIGGER_RES${NC}"
        exit 1
    fi
    echo -e "   ${GREEN}✓ job_id = ${YELLOW}$JOB_ID${NC}"

    # ── BƯỚC 2: Polling cho đến khi xong ────────────────────────────────────
    echo ""
    echo -e "${BOLD}▶ Polling: GET /jobs/$JOB_ID${NC}"
    print_cmd "curl -s http://localhost:8000/jobs/$JOB_ID"
    echo -e "${DIM}  (Đang chờ worker xử lý xong...)${NC}"

    local max_retries=90
    local attempt=1
    while [ $attempt -le $max_retries ]; do
        local JOB_RES=$(curl -s "http://localhost:8000/jobs/$JOB_ID")
        local STATUS=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('status', ''))" 2>/dev/null || echo "")

        if [ "$STATUS" = "succeeded" ] || [ "$STATUS" = "failed" ]; then
            # In raw JSON response đầy đủ
            echo -e "${DIM}  → Response (lần poll cuối):${NC}"
            echo "$JOB_RES" | python3 -m json.tool 2>/dev/null | sed 's/^/     /' || echo "     $JOB_RES"

            if [ "$STATUS" = "failed" ]; then
                local ERR=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('error_message', 'unknown'))" 2>/dev/null || echo "unknown")
                echo -e "${RED}[FAIL] Job thất bại! error_message: $ERR${NC}"
                exit 1
            fi
            break
        fi
        printf "\r${DIM}  → Attempt %d: status = %-10s${NC}" "$attempt" "$STATUS"
        sleep 1
        ((attempt++))
    done

    if [ $attempt -gt $max_retries ]; then
        echo -e "${RED}[FAIL] TIMEOUT: Job vẫn chạy sau 90 giây! Ollama có thể đang quá tải.${NC}"
        exit 1
    fi

    # ── BƯỚC 3: Đọc metrics từ JSON ─────────────────────────────────────────
    local PROCESSED=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('docs_processed', 0))" 2>/dev/null || echo "0")
    local SKIPPED=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('docs_skipped', 0))" 2>/dev/null || echo "0")
    local UPDATED=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('docs_updated', 0))" 2>/dev/null || echo "0")

    # ── BƯỚC 4: Assert & giải thích ─────────────────────────────────────────
    echo ""
    echo -e "${BOLD}▶ Kiểm tra kết quả (Kỳ vọng vs Thực tế):${NC}"
    echo -e "   docs_processed : kỳ vọng ${YELLOW}$expect_processed${NC}  →  thực tế ${YELLOW}$PROCESSED${NC}"
    echo -e "   docs_skipped   : kỳ vọng ${YELLOW}$expect_skipped${NC}  →  thực tế ${YELLOW}$SKIPPED${NC}"
    echo -e "   docs_updated   : kỳ vọng ${YELLOW}$expect_updated${NC}  →  thực tế ${YELLOW}$UPDATED${NC}"

    if [ "$PROCESSED" != "$expect_processed" ] || [ "$SKIPPED" != "$expect_skipped" ] || [ "$UPDATED" != "$expect_updated" ]; then
        echo -e "${RED}[FAIL] Thống kê không khớp kỳ vọng!${NC}"
        echo -e "${RED}   => Logic 3 nhánh (Skip/Update/Insert) chưa đúng!${NC}"
        exit 1
    fi
    echo -e "${GREEN}   [PASS] Thống kê khớp hoàn toàn. ✓${NC}"
}

# ─────────────────────────────────────────────
# CHẠY SETUP
# ─────────────────────────────────────────────
setup_env

# =============================================================
# KỊCH BẢN 1: NẠP LẦN ĐẦU TIÊN
# =============================================================
print_section "KỊCH BẢN 1: NẠP LẦN ĐẦU TIÊN (Expect: Processed=1)"

echo -e "${BOLD}▶ Chuẩn bị file test:${NC}"
print_cmd "echo 'Đây là file test dài.' > $TEST_FILE  (+ 20 dòng nội dung dài...)"
echo "Đây là file test dài." > "$TEST_FILE"
for i in {1..20}; do
    echo "Dòng $i: Thêm thật nhiều nội dung vào đây để vượt qua giới hạn chunk_size 500 ký tự. Càng dài càng tốt để chắc chắn nó bị cắt thành ít nhất 2 hoặc 3 chunks khác nhau." >> "$TEST_FILE"
done
echo -e "   ${GREEN}✓ File đã tạo (dài > 500 chars → chắc chắn tạo nhiều chunk)${NC}"

run_ingest "Lần 1 - Nạp mới" 1 0 0

echo ""
echo -e "${BOLD}▶ Kiểm tra vector count trong Qdrant:${NC}"
print_cmd "curl -s -X POST http://localhost:6333/collections/$COLLECTION_NAME/points/count -H 'Content-Type: application/json' -d '{\"filter\": {\"must\": [{\"key\": \"source_file\", \"match\": {\"value\": \"incremental_test.txt\"}}]}}'"
COUNT_1=$(get_vector_count)
echo -e "   → Số vector của file này trong Qdrant: ${YELLOW}$COUNT_1${NC}"
if [ "$COUNT_1" -lt 2 ]; then
    echo -e "${RED}[FAIL] File dài phải tạo >= 2 chunks. Hiện chỉ có $COUNT_1.${NC}"
    exit 1
fi
echo -e "${GREEN}   [PASS] Qdrant có $COUNT_1 vector. ✓${NC}"
echo -e "${DIM}   (Mỗi chunk = 1 vector. File dài → nhiều chunk → nhiều vector như mong đợi.)${NC}"

# =============================================================
# KỊCH BẢN 2: IDEMPOTENCY — nạp lại y nguyên
# =============================================================
print_section "KỊCH BẢN 2: IDEMPOTENCY — NẠP LẠI CÙNG NỘI DUNG (Expect: Skipped=1)"

echo -e "${DIM}   (File KHÔNG bị sửa. Hash sha256 vẫn như cũ → hệ thống phải phát hiện và bỏ qua.)${NC}"

run_ingest "Lần 2 - Nạp lại cùng nội dung" 0 1 0

echo ""
echo -e "${BOLD}▶ Kiểm tra vector count không thay đổi:${NC}"
COUNT_2=$(get_vector_count)
echo -e "   → Vector count hiện tại: ${YELLOW}$COUNT_2${NC}  (Trước đó: ${YELLOW}$COUNT_1${NC})"
if [ "$COUNT_2" != "$COUNT_1" ]; then
    echo -e "${RED}[FAIL] Vector count thay đổi! Lẽ ra phải giữ nguyên = $COUNT_1${NC}"
    exit 1
fi
echo -e "${GREEN}   [PASS] Vector count không đổi ($COUNT_2 = $COUNT_1). ✓${NC}"
echo -e "${DIM}   (Toàn bộ bước embed + upsert đã bị skip → tiết kiệm 100% tài nguyên tính toán.)${NC}"

# =============================================================
# KỊCH BẢN 3: UPDATE — sửa nội dung → xóa vector cũ, tạo mới
# =============================================================
print_section "KỊCH BẢN 3: UPDATE — SỬA NỘI DUNG FILE (Expect: Updated=1)"

echo -e "${BOLD}▶ Chuẩn bị: Làm ngắn file (nội dung thay đổi hoàn toàn):${NC}"
print_cmd "echo 'File đã bị làm ngắn lại rất nhiều.' > $TEST_FILE"
sleep 2  # Đảm bảo ghi file xong giữa WSL và Docker Volume
echo "File đã bị làm ngắn lại rất nhiều. Giờ chỉ còn đúng 1 chunk này thôi." > "$TEST_FILE"
echo -e "   ${GREEN}✓ File đã viết lại (ngắn hơn → hash mới → phải detect UPDATE)${NC}"

run_ingest "Lần 3 - Nạp file bị cắt ngắn" 0 0 1

echo ""
echo -e "${BOLD}▶ Kiểm tra vector count giảm (vector cũ đã bị xóa, chỉ còn 1 chunk mới):${NC}"
COUNT_3=$(get_vector_count)
echo -e "   → Vector count hiện tại: ${YELLOW}$COUNT_3${NC}  (Trước đó: ${YELLOW}$COUNT_1${NC})"
if [ "$COUNT_3" -ge "$COUNT_1" ]; then
    echo -e "${RED}[FAIL] Qdrant count ($COUNT_3) >= count cũ ($COUNT_1)!${NC}"
    echo -e "${RED}   => Các chunk dư thừa chưa bị xóa. Code thiếu nhánh delete vectors cũ.${NC}"
    exit 1
fi
echo -e "${GREEN}   [PASS] Vector count giảm từ $COUNT_1 → $COUNT_3 (vector cũ đã bị xóa). ✓${NC}"
echo -e "${DIM}   (Hệ thống: phát hiện hash mới → xóa toàn bộ vector cũ theo source_file → embed và upsert lại.)${NC}"

# =============================================================
# TỔNG KẾT
# =============================================================
echo ""
echo -e "${GREEN}${BOLD}╔══════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}${BOLD}║  ✅ HOÀN TẤT! TẤT CẢ 3 KỊCH BẢN ĐỀU PASS  ║${NC}"
echo -e "${GREEN}${BOLD}╚══════════════════════════════════════════════╝${NC}"
echo ""
echo -e "   ${CYAN}Kịch bản 1 — Nạp mới:     ${GREEN}PASS${NC} (docs_processed=1, vector count=$COUNT_1)"
echo -e "   ${CYAN}Kịch bản 2 — Idempotency: ${GREEN}PASS${NC} (docs_skipped=1, vector count không đổi)"
echo -e "   ${CYAN}Kịch bản 3 — Update:      ${GREEN}PASS${NC} (docs_updated=1, vector count giảm $COUNT_1→$COUNT_3)"
echo ""
# trap 'restore_inbox' EXIT sẽ tự chạy sau đây
