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
echo -e "${CYAN} 🚀 E2E ASYNC INGESTION TEST SUITE (AUTO-POLLING) 🚀 ${NC}"
echo -e "${CYAN}======================================================${NC}"

# ─────────────────────────────────────────────
# BƯỚC 0: Chuẩn bị dữ liệu test
# ─────────────────────────────────────────────
print_section "0. CHUẨN BỊ DỮ LIỆU"

mkdir -p data/inbox
FILE_COUNT=$(find data/inbox -maxdepth 1 -type f | wc -l)
DUMMY_CREATED=false

if [ "$FILE_COUNT" -eq 0 ]; then
    echo "This is an automated test document from the E2E script." > data/inbox/test_e2e_dummy.txt
    DUMMY_CREATED=true
    echo -e "${YELLOW}[AUTO]${NC} Inbox rỗng → tự tạo file dummy 'test_e2e_dummy.txt'."
else
    echo -e "${GREEN}[OK]${NC} Inbox có ${YELLOW}$FILE_COUNT${NC} file sẵn sàng xử lý."
fi

# Cleanup khi thoát
cleanup() {
    if [ "$DUMMY_CREATED" = true ]; then
        rm -f data/inbox/test_e2e_dummy.txt
        echo -e "\n${DIM}[Cleanup] Đã xóa file dummy.${NC}"
    fi
}
trap 'cleanup' EXIT

# ─────────────────────────────────────────────
# BƯỚC 1: Health Check
# ─────────────────────────────────────────────
print_section "1. HEALTH CHECK"

echo -e "${BOLD}▶ Kiểm tra API còn sống không:${NC}"
print_cmd "curl -s -f http://localhost:8000/health"
if curl -s -f http://localhost:8000/health > /dev/null; then
    echo -e "${GREEN}   [PASS] API đang chạy. ✓${NC}"
else
    echo -e "${RED}   [FAIL] API không phản hồi! Hãy đảm bảo docker-compose đang chạy.${NC}"
    exit 1
fi

# ─────────────────────────────────────────────
# BƯỚC 2: Kích hoạt Ingestion
# ─────────────────────────────────────────────
print_section "2. KÍCH HOẠT INGESTION"

echo -e "${BOLD}▶ Bắn API: POST /ingest/run${NC}"
print_cmd "curl -s -X POST http://localhost:8000/ingest/run"

HTTP_RESPONSE=$(curl -s -w "\n%{http_code}" -X POST http://localhost:8000/ingest/run)
HTTP_BODY=$(echo "$HTTP_RESPONSE" | sed -e '$d')
HTTP_STATUS=$(echo "$HTTP_RESPONSE" | tail -n1)

print_response "$HTTP_BODY"

# Kiểm tra Folder Lock
if [ "$HTTP_STATUS" -eq 409 ]; then
    echo -e "${YELLOW}[SKIP]${NC} HTTP 409 Conflict — Folder đang bị khóa bởi job khác. 🔒"
    echo -e "${YELLOW}=> Đây là tính năng Folder Lock hoạt động đúng! Hãy đợi job hiện tại xong.${NC}"
    exit 0
elif [ "$HTTP_STATUS" -ne 202 ] && [ "$HTTP_STATUS" -ne 200 ]; then
    echo -e "${RED}[FAIL] HTTP $HTTP_STATUS — Lỗi không mong đợi.${NC}"
    exit 1
fi

JOB_ID=$(echo "$HTTP_BODY" | python3 -c "import sys, json; print(json.load(sys.stdin).get('job_id', ''))" 2>/dev/null || echo "")

if [ -z "$JOB_ID" ]; then
    echo -e "${RED}[FAIL] Không lấy được job_id từ response!${NC}"
    exit 1
fi

echo -e "${GREEN}   ✓ job_id = ${YELLOW}$JOB_ID${NC}"
echo -e "${DIM}   (HTTP $HTTP_STATUS — API trả về ngay lập tức < 500ms, xử lý chạy ngầm phía sau.)${NC}"

# ─────────────────────────────────────────────
# BƯỚC 3: Polling Job Status
# ─────────────────────────────────────────────
print_section "3. POLLING TIẾN ĐỘ JOB"

echo -e "${BOLD}▶ Polling: GET /jobs/$JOB_ID${NC}"
print_cmd "curl -s http://localhost:8000/jobs/$JOB_ID"
echo -e "${DIM}  (Script tự động gọi mỗi 2 giây — bạn không cần nhập job_id tay.)${NC}\n"

max_retries=120   # 240 giây timeout
attempt=1
JOB_RES=""

while [ $attempt -le $max_retries ]; do
    JOB_RES=$(curl -s "http://localhost:8000/jobs/$JOB_ID")
    STATUS=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('status', ''))" 2>/dev/null || echo "")

    if [ "$STATUS" = "succeeded" ] || [ "$STATUS" = "failed" ]; then
        break
    fi

    echo -e "   → Attempt $attempt: status = ${CYAN}$STATUS${NC} ... chờ 2s"
    sleep 2
    ((attempt++))
done

# Hết timeout
if [ $attempt -gt $max_retries ]; then
    echo -e "${RED}[FAIL] TIMEOUT: Job vẫn chạy sau 120 giây!${NC}"
    echo -e "${RED}   => Ollama/Qdrant có thể đang quá tải hoặc chưa load xong model.${NC}"
    exit 1
fi

# ─────────────────────────────────────────────
# BƯỚC 4: Hiện kết quả và giải thích
# ─────────────────────────────────────────────
print_section "4. KẾT QUẢ CUỐI CÙNG"

echo -e "${BOLD}▶ Response đầy đủ từ GET /jobs/$JOB_ID:${NC}"
print_response "$JOB_RES"

# Parse các trường quan trọng
PROCESSED=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('docs_processed', 0))" 2>/dev/null || echo "0")
FAILED=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('docs_failed', 0))" 2>/dev/null || echo "0")
SKIPPED=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('docs_skipped', 0))" 2>/dev/null || echo "0")
UPDATED=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('docs_updated', 0))" 2>/dev/null || echo "0")
TOTAL=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('docs_total', 0))" 2>/dev/null || echo "0")
DURATION=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('duration_seconds', 0))" 2>/dev/null || echo "0")

echo ""
echo -e "${BOLD}▶ Giải thích từng trường:${NC}"
echo -e "   ${YELLOW}docs_total${NC}     = $TOTAL   → Tổng số file tìm thấy trong inbox"
echo -e "   ${GREEN}docs_processed${NC} = $PROCESSED   → File được nạp mới hoàn toàn (embed + upsert vào Qdrant)"
echo -e "   ${CYAN}docs_skipped${NC}   = $SKIPPED   → File không đổi nội dung → bỏ qua (tiết kiệm tài nguyên)"
echo -e "   ${MAGENTA}docs_updated${NC}   = $UPDATED   → File thay đổi nội dung → xóa vector cũ + nạp lại"
echo -e "   ${RED}docs_failed${NC}    = $FAILED   → File xử lý thất bại (lỗi embed, parse...)"
echo -e "   ${DIM}duration_seconds${NC} = ${DURATION}s"

if [ "$STATUS" = "succeeded" ]; then
    echo ""
    echo -e "${MAGENTA}${BOLD}✨ 🌟 🎊  CONGRATULATIONS!  🎊 🌟 ✨${NC}"
    echo -e "${GREEN}${BOLD}✅ Job hoàn thành thành công!${NC}"
    echo -e "${GREEN}   Processed: $PROCESSED | Skipped: $SKIPPED | Updated: $UPDATED | Failed: $FAILED${NC}"
    exit 0
elif [ "$STATUS" = "failed" ]; then
    ERR_MSG=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('error_message', 'Unknown error'))" 2>/dev/null || echo "Unknown error")
    echo ""
    echo -e "${RED}${BOLD}❌ Job thất bại!${NC}"
    echo -e "${RED}   error_message: $ERR_MSG${NC}"
    echo -e "${DIM}   => Kiểm tra docker logs fpt-worker để xem chi tiết traceback.${NC}"
    exit 1
fi
