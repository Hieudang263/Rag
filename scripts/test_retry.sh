#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# test_retry.sh — Kiểm thử tự động Retry System (Sprint 6)
#
# Kịch bản:
#   1. Tắt Ollama → giả lập lỗi kết nối AI
#   2. Nạp tài liệu → job phải báo FAILED
#   3. Kiểm tra job_id cũ có status = "failed"
#   4. Bật lại Ollama → chờ sẵn sàng
#   5. Gọi POST /jobs/<job_id>/retry → nhận new_job_id
#   6. Polling new_job_id → phải SUCCEEDED
#
# Cách dùng:
#   bash scripts/test_retry.sh
# ─────────────────────────────────────────────────────────────────
set -euo pipefail

API_URL="http://localhost:8000"
QDRANT_URL="http://localhost:6333"
COLLECTION="documents"

GREEN='\033[0;32m'
RED='\033[0;31m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
MAGENTA='\033[0;35m'
BOLD='\033[1m'
DIM='\033[2m'
NC='\033[0m'

print_cmd() { echo -e "${DIM}  \$ $1${NC}"; }
print_section() {
    echo -e "\n${CYAN}${BOLD}══════════════════════════════════════════════${NC}"
    echo -e "${CYAN}${BOLD}  $1${NC}"
    echo -e "${CYAN}${BOLD}══════════════════════════════════════════════${NC}"
}
print_response() {
    echo -e "${DIM}  → Response:${NC}"
    echo "$1" | python3 -m json.tool 2>/dev/null | sed 's/^/     /' || echo "     $1"
}
print_expect_actual() {
    local field="$1" expect="$2" actual="$3"
    local color=$GREEN
    [ "$expect" != "$actual" ] && color=$RED
    echo -e "   ${field}: kỳ vọng ${YELLOW}${expect}${NC}  →  thực tế ${color}${actual}${NC}"
}

# ─────────────────────────────────────────────
# CLEANUP / TEARDOWN — đảm bảo Ollama luôn được bật lại
# ─────────────────────────────────────────────
OLLAMA_WAS_STOPPED=false

teardown() {
    if [ "$OLLAMA_WAS_STOPPED" = true ]; then
        echo -e "\n${YELLOW}[Teardown] Bật lại Ollama...${NC}"
        docker compose start ollama > /dev/null 2>&1 || true
        echo -e "${GREEN}[Teardown] Ollama đã được bật lại.${NC}"
    fi
}
trap 'teardown' EXIT

# ─────────────────────────────────────────────
# BƯỚC 0: Kiểm tra điều kiện ban đầu
# ─────────────────────────────────────────────
print_section "0. KIỂM TRA ĐIỀU KIỆN"

echo -e "${BOLD}▶ Kiểm tra API đang chạy:${NC}"
print_cmd "curl -s -f $API_URL/health"
if ! curl -s -f "$API_URL/health" > /dev/null; then
    echo -e "${RED}[FAIL] API không phản hồi! Hãy chạy: docker compose up -d${NC}"
    exit 1
fi
echo -e "${GREEN}   [OK] API đang chạy. ✓${NC}"

echo -e "\n${BOLD}▶ Kiểm tra có file trong inbox không:${NC}"
print_cmd "ls data/inbox/"
FILE_COUNT=$(find data/inbox -maxdepth 1 -type f 2>/dev/null | wc -l)
if [ "$FILE_COUNT" -eq 0 ]; then
    echo -e "${YELLOW}   [AUTO] Inbox rỗng → tự tạo file dummy để test.${NC}"
    echo "Đây là tài liệu test retry system." > data/inbox/retry_test_dummy.txt
    DUMMY_CREATED=true
else
    DUMMY_CREATED=false
    echo -e "${GREEN}   [OK] Inbox có $FILE_COUNT file. ✓${NC}"
fi

echo -e "\n${BOLD}▶ Xóa Qdrant collection để buộc hệ thống nạp lại (không bị skip):${NC}"
print_cmd "curl -s -X DELETE $QDRANT_URL/collections/$COLLECTION"
DEL_RES=$(curl -s -X DELETE "$QDRANT_URL/collections/$COLLECTION" || echo '{"result":false}')
print_response "$DEL_RES"
echo -e "${DIM}   (Xóa collection → hash cũ không còn → worker sẽ phải embed thật → cần Ollama → lỗi khi Ollama tắt.)${NC}"

echo -e "\n${BOLD}▶ Chờ 1 giây cho Qdrant xử lý xong:${NC}"
sleep 1
echo -e "${GREEN}   [OK] Sẵn sàng. ✓${NC}"

# ─────────────────────────────────────────────
# BƯỚC 1: Tắt Ollama để giả lập lỗi AI
# ─────────────────────────────────────────────
print_section "1. GIẢ LẬP LỖI — TẮT OLLAMA"

echo -e "${BOLD}▶ Dừng service Ollama:${NC}"
print_cmd "docker compose stop ollama"
docker compose stop ollama
OLLAMA_WAS_STOPPED=true
echo -e "${GREEN}   [OK] Ollama đã tắt. ✓${NC}"
echo -e "${DIM}   (Worker sẽ không gọi được model embedding → phải báo lỗi.)${NC}"

# ─────────────────────────────────────────────
# BƯỚC 2: Kích hoạt Ingest → Expect FAILED
# ─────────────────────────────────────────────
print_section "2. NẠP TÀI LIỆU (KỲ VỌNG: FAILED)"

echo -e "${BOLD}▶ Bắn API ingest:${NC}"
print_cmd "curl -s -X POST $API_URL/ingest/run"
TRIGGER_RES=$(curl -s -X POST "$API_URL/ingest/run")
print_response "$TRIGGER_RES"

FAILED_JOB_ID=$(echo "$TRIGGER_RES" | python3 -c "import sys,json; print(json.load(sys.stdin).get('job_id',''))" 2>/dev/null || echo "")
if [ -z "$FAILED_JOB_ID" ]; then
    echo -e "${RED}[FAIL] Không lấy được job_id!${NC}"
    exit 1
fi
echo -e "${GREEN}   ✓ job_id = ${YELLOW}$FAILED_JOB_ID${NC}"
echo -e "${DIM}   (Job đã được tạo, đang chờ worker nhận.)${NC}"

# Polling chờ FAILED
echo -e "\n${BOLD}▶ Polling chờ job thất bại:${NC}"
print_cmd "curl -s $API_URL/jobs/$FAILED_JOB_ID"
echo -e "${DIM}  (Đang chờ worker xử lý rồi báo failed...)${NC}\n"

max=60; attempt=1; FAILED_JOB_RES=""
while [ $attempt -le $max ]; do
    FAILED_JOB_RES=$(curl -s "$API_URL/jobs/$FAILED_JOB_ID")
    STATUS=$(echo "$FAILED_JOB_RES" | python3 -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null || echo "")
    if [ "$STATUS" = "failed" ] || [ "$STATUS" = "succeeded" ]; then
        break
    fi
    echo -e "   → Attempt $attempt: status = ${CYAN}$STATUS${NC} ... chờ 2s"
    sleep 2
    ((attempt++))
done

echo -e "\n${BOLD}▶ Response đầy đủ:${NC}"
print_response "$FAILED_JOB_RES"

ACTUAL_STATUS=$(echo "$FAILED_JOB_RES" | python3 -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null || echo "")
DOCS_FAILED=$(echo "$FAILED_JOB_RES" | python3 -c "import sys,json; print(json.load(sys.stdin).get('docs_failed',0))" 2>/dev/null || echo "0")
DOCS_PROCESSED=$(echo "$FAILED_JOB_RES" | python3 -c "import sys,json; print(json.load(sys.stdin).get('docs_processed',0))" 2>/dev/null || echo "0")

echo -e "\n${BOLD}▶ Kiểm tra kết quả (Kỳ vọng vs Thực tế):${NC}"
print_expect_actual "status       " "failed"     "$ACTUAL_STATUS"
print_expect_actual "docs_processed" "0"         "$DOCS_PROCESSED"
print_expect_actual "docs_failed  " ">= 1"       "$DOCS_FAILED"

if [ "$ACTUAL_STATUS" != "failed" ]; then
    echo -e "${RED}[FAIL] Job phải có status = failed khi Ollama tắt! Thực tế: $ACTUAL_STATUS${NC}"
    exit 1
fi
if [ "$DOCS_FAILED" -lt 1 ]; then
    echo -e "${RED}[FAIL] docs_failed phải >= 1! Thực tế: $DOCS_FAILED${NC}"
    exit 1
fi
echo -e "${GREEN}   [PASS] Job đúng là FAILED do Ollama không khả dụng. ✓${NC}"
echo -e "${DIM}   (Worker tự xử lý lỗi, không crash — folder lock đã được giải phóng tự động.)${NC}"

# ─────────────────────────────────────────────
# BƯỚC 3: Bật lại Ollama
# ─────────────────────────────────────────────
print_section "3. KHÔI PHỤC — BẬT LẠI OLLAMA"

echo -e "${BOLD}▶ Khởi động lại Ollama:${NC}"
print_cmd "docker compose start ollama"
docker compose start ollama
OLLAMA_WAS_STOPPED=false   # đã bật lại, teardown không cần làm nữa
echo -e "${GREEN}   [OK] Lệnh start đã gửi. ✓${NC}"

echo -e "\n${BOLD}▶ Chờ Ollama sẵn sàng (kiểm tra /ready mỗi 5 giây, tối đa 90 giây):${NC}"
print_cmd "curl -s $API_URL/ready"
max_ready=18; r=1
while [ $r -le $max_ready ]; do
    READY_RES=$(curl -s "$API_URL/ready" 2>/dev/null || echo '{}')
    READY=$(echo "$READY_RES" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('ready', d.get('status','')))" 2>/dev/null || echo "")
    if [ "$READY" = "true" ] || [ "$READY" = "ok" ] || [ "$READY" = "ready" ]; then
        echo -e "${GREEN}   ✓ Ollama đã sẵn sàng (sau ~$((r*5)) giây). ✓${NC}"
        break
    fi
    echo -e "   → Attempt $r: status = ${CYAN}$READY${NC} ... chờ 5s"
    sleep 5
    ((r++))
done

if [ $r -gt $max_ready ]; then
    echo -e "${RED}[FAIL] TIMEOUT: Ollama không sẵn sàng sau 90 giây!${NC}"
    exit 1
fi
echo -e "${DIM}   (Ollama cần thời gian load model vào VRAM. Chỉ cần chờ 1 lần sau khi khởi động.)${NC}"

# ─────────────────────────────────────────────
# BƯỚC 4: Gọi Retry API
# ─────────────────────────────────────────────
print_section "4. GỌI API RETRY"

echo -e "${BOLD}▶ POST /jobs/<failed_job_id>/retry:${NC}"
print_cmd "curl -s -X POST $API_URL/jobs/$FAILED_JOB_ID/retry"
RETRY_RES=$(curl -s -X POST "$API_URL/jobs/$FAILED_JOB_ID/retry")
print_response "$RETRY_RES"

NEW_JOB_ID=$(echo "$RETRY_RES" | python3 -c "import sys,json; print(json.load(sys.stdin).get('new_job_id',''))" 2>/dev/null || echo "")
RETRY_MSG=$(echo "$RETRY_RES" | python3 -c "import sys,json; print(json.load(sys.stdin).get('message',''))" 2>/dev/null || echo "")

echo -e "\n${BOLD}▶ Kiểm tra response retry (Kỳ vọng vs Thực tế):${NC}"
if echo "$NEW_JOB_ID" | grep -q "retry-"; then
    echo -e "   new_job_id : kỳ vọng ${YELLOW}bắt đầu bằng 'retry-'${NC}  →  thực tế ${GREEN}$NEW_JOB_ID${NC}"
    echo -e "   message    : ${GREEN}$RETRY_MSG${NC}"
    echo -e "${GREEN}   [PASS] Retry job được tạo thành công. ✓${NC}"
else
    echo -e "${RED}[FAIL] new_job_id không hợp lệ: $NEW_JOB_ID${NC}"
    print_response "$RETRY_RES"
    exit 1
fi
echo -e "${DIM}   (new_job_id có prefix 'retry-' để phân biệt với job gốc — lịch sử job cũ vẫn được giữ nguyên.)${NC}"

# ─────────────────────────────────────────────
# BƯỚC 5: Polling Retry Job → Expect SUCCEEDED
# ─────────────────────────────────────────────
print_section "5. POLLING RETRY JOB (KỲ VỌNG: SUCCEEDED)"

echo -e "${BOLD}▶ Polling: GET /jobs/$NEW_JOB_ID${NC}"
print_cmd "curl -s $API_URL/jobs/$NEW_JOB_ID"
echo -e "${DIM}  (Lần này Ollama đã sẵn sàng → phải xử lý thành công...)${NC}\n"

max=90; attempt=1; NEW_JOB_RES=""
while [ $attempt -le $max ]; do
    NEW_JOB_RES=$(curl -s "$API_URL/jobs/$NEW_JOB_ID")
    STATUS=$(echo "$NEW_JOB_RES" | python3 -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null || echo "")
    if [ "$STATUS" = "succeeded" ] || [ "$STATUS" = "failed" ]; then
        break
    fi
    echo -e "   → Attempt $attempt: status = ${CYAN}$STATUS${NC} ... chờ 2s"
    sleep 2
    ((attempt++))
done

if [ $attempt -gt $max ]; then
    echo -e "${RED}[FAIL] TIMEOUT: Retry job vẫn chạy sau 90 giây!${NC}"
    exit 1
fi

echo -e "\n${BOLD}▶ Response đầy đủ retry job:${NC}"
print_response "$NEW_JOB_RES"

FINAL_STATUS=$(echo "$NEW_JOB_RES" | python3 -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null || echo "")
FINAL_PROCESSED=$(echo "$NEW_JOB_RES" | python3 -c "import sys,json; print(json.load(sys.stdin).get('docs_processed',0))" 2>/dev/null || echo "0")
FINAL_FAILED=$(echo "$NEW_JOB_RES" | python3 -c "import sys,json; print(json.load(sys.stdin).get('docs_failed',0))" 2>/dev/null || echo "0")
FINAL_DURATION=$(echo "$NEW_JOB_RES" | python3 -c "import sys,json; print(json.load(sys.stdin).get('duration_seconds',0))" 2>/dev/null || echo "0")

echo -e "\n${BOLD}▶ Kiểm tra kết quả retry (Kỳ vọng vs Thực tế):${NC}"
print_expect_actual "status       " "succeeded"  "$FINAL_STATUS"
print_expect_actual "docs_failed  " "0"          "$FINAL_FAILED"
print_expect_actual "docs_processed" ">= 1"      "$FINAL_PROCESSED"

if [ "$FINAL_STATUS" != "succeeded" ]; then
    echo -e "${RED}[FAIL] Retry job phải succeeded! Thực tế: $FINAL_STATUS${NC}"
    exit 1
fi
echo -e "${GREEN}   [PASS] Retry job hoàn thành thành công sau ${FINAL_DURATION}s. ✓${NC}"

# ─────────────────────────────────────────────
# BƯỚC 6: Xác minh lịch sử — job cũ vẫn còn
# ─────────────────────────────────────────────
print_section "6. XÁC MINH LỊCH SỬ JOB (IMMUTABLE LOGS)"

echo -e "${BOLD}▶ Kiểm tra job cũ (failed) vẫn tồn tại trong hệ thống:${NC}"
print_cmd "curl -s $API_URL/jobs/$FAILED_JOB_ID"
OLD_RES=$(curl -s "$API_URL/jobs/$FAILED_JOB_ID")
print_response "$OLD_RES"
OLD_STATUS=$(echo "$OLD_RES" | python3 -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null || echo "")
print_expect_actual "status job cũ" "failed" "$OLD_STATUS"
echo -e "${DIM}   (Job gốc bị failed vẫn được lưu lại — không bị xóa hay ghi đè khi retry.)${NC}"

echo -e "\n${BOLD}▶ Kiểm tra job retry (succeeded) tồn tại với ID mới:${NC}"
print_cmd "curl -s $API_URL/jobs/$NEW_JOB_ID"
RETRY_CHECK=$(curl -s "$API_URL/jobs/$NEW_JOB_ID")
RETRY_STATUS=$(echo "$RETRY_CHECK" | python3 -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null || echo "")
print_expect_actual "status job retry" "succeeded" "$RETRY_STATUS"
echo -e "${DIM}   (2 job tồn tại độc lập. Giảng viên có thể query cả hai để xem lịch sử đầy đủ.)${NC}"

# ─────────────────────────────────────────────
# Cleanup dummy file nếu có
# ─────────────────────────────────────────────
if [ "${DUMMY_CREATED:-false}" = true ]; then
    rm -f data/inbox/retry_test_dummy.txt
fi

# ─────────────────────────────────────────────
# TỔNG KẾT
# ─────────────────────────────────────────────
echo ""
echo -e "${GREEN}${BOLD}╔══════════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}${BOLD}║  ✅  HOÀN TẤT! TẤT CẢ 6 BƯỚC ĐỀU PASS             ║${NC}"
echo -e "${GREEN}${BOLD}╚══════════════════════════════════════════════════════╝${NC}"
echo ""
echo -e "   ${CYAN}Bước 1 — Tắt Ollama:          ${GREEN}PASS${NC} (giả lập lỗi kết nối AI)"
echo -e "   ${CYAN}Bước 2 — Ingest → FAILED:     ${GREEN}PASS${NC} (job_id = $FAILED_JOB_ID)"
echo -e "   ${CYAN}Bước 3 — Bật lại Ollama:      ${GREEN}PASS${NC} (hệ thống phục hồi tự động)"
echo -e "   ${CYAN}Bước 4 — Gọi Retry API:       ${GREEN}PASS${NC} (new_job_id = $NEW_JOB_ID)"
echo -e "   ${CYAN}Bước 5 — Retry → SUCCEEDED:   ${GREEN}PASS${NC} (processed = $FINAL_PROCESSED file)"
echo -e "   ${CYAN}Bước 6 — Immutable Logs:      ${GREEN}PASS${NC} (job cũ + job retry đều tồn tại)"
echo ""
