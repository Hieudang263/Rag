#!/usr/bin/env bash
set -euo pipefail

GREEN='\033[0;32m'
RED='\033[0;31m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
NC='\033[0m'

INBOX_DIR="data/inbox"
BACKUP_DIR="data/.inbox_backup"
TEST_FILE="$INBOX_DIR/incremental_test.txt"
COLLECTION_NAME="documents"

echo -e "${CYAN}======================================================${NC}"
echo -e "${CYAN} 🚀 E2E INCREMENTAL INGESTION TEST SUITE (Task 2.5.2) ${NC}"
echo -e "${CYAN} Lưu ý: Chỉ 1 người chạy script này tại 1 thời điểm!  ${NC}"
echo -e "${CYAN}======================================================${NC}\n"

# -----------------
# HÀM BẢO VỆ DỮ LIỆU & TEARDOWN
# -----------------
restore_inbox() {
    echo -e "\n${YELLOW}=== TEARDOWN: Trả lại hiện trạng hệ thống ===${NC}"
    rm -f "$TEST_FILE"

    # Dọn dẹp Qdrant (Cô lập theo doc_id/source_file) để không làm rác kết quả /search của team
    curl -s -X POST "http://localhost:6333/collections/$COLLECTION_NAME/points/delete" \
      -H 'Content-Type: application/json' \
      -d '{"filter": {"must": [{"key": "source_file", "match": {"value": "incremental_test.txt"}}]}}' > /dev/null

    if [ -d "$BACKUP_DIR" ]; then
        # Trả lại file cho đồng đội
        mv "$BACKUP_DIR"/* "$INBOX_DIR"/ 2>/dev/null || true
        rm -rf "$BACKUP_DIR"
        echo -e "${GREEN}   [OK] Đã hoàn trả các file về $INBOX_DIR.${NC}"
    fi
}

# Đăng ký hàm restore chạy tự động khi script thoát (bất kể lý do gì)
trap 'restore_inbox' EXIT

# -----------------
# HÀM SETUP & CÔ LẬP
# -----------------
setup_env() {
    echo -e "${YELLOW}0. SETUP & CÔ LẬP MÔI TRƯỜNG${NC}"

    # Check 1: Chống ghi đè backup cũ nếu script bị crash mất điện lần trước
    if [ -d "$BACKUP_DIR" ] && [ "$(ls -A "$BACKUP_DIR" 2>/dev/null)" ]; then
        echo -e "${RED}[FATAL] Thư mục backup ($BACKUP_DIR) đang chứa dữ liệu chưa được restore!${NC}"
        echo -e "${RED}   => Có thể lần chạy trước bị crash cứng. Hãy kiểm tra và restore thủ công trước khi chạy lại test.${NC}"
        # Xoá trap để tránh việc ghi đè rỗng
        trap - EXIT
        exit 1
    fi

    # Check 2: Chống 'rút thảm' job của người khác đang chạy
    echo -n "   Kiểm tra các Job đang chạy... "
    local RUNNING_JOBS=$(curl -s "http://localhost:8000/jobs?status=running" | grep -o '"total_count":[0-9]*' | grep -o '[0-9]*')
    local QUEUED_JOBS=$(curl -s "http://localhost:8000/jobs?status=queued" | grep -o '"total_count":[0-9]*' | grep -o '[0-9]*')

    if [ "$RUNNING_JOBS" != "0" ] || [ "$QUEUED_JOBS" != "0" ]; then
        echo -e "${RED}[FAIL] Đang có $RUNNING_JOBS job running và $QUEUED_JOBS job queued!${NC}"
        echo -e "${RED}   => Hãy đợi job của đồng đội chạy xong rồi mới test để tránh tranh chấp folder inbox.${NC}"
        exit 1
    fi
    echo -e "${GREEN}[OK] Hệ thống rảnh rỗi.${NC}"

    # Backup & Cô lập
    mkdir -p "$BACKUP_DIR"
    mv "$INBOX_DIR"/* "$BACKUP_DIR"/ 2>/dev/null || true
    echo -e "${GREEN}   [OK] Đã backup và làm trống $INBOX_DIR để test cô lập.${NC}"

    # Dọn dẹp Qdrant (Cô lập theo doc_id/source_file)
    curl -s -X POST "http://localhost:6333/collections/$COLLECTION_NAME/points/delete" \
      -H 'Content-Type: application/json' \
      -d '{"filter": {"must": [{"key": "source_file", "match": {"value": "incremental_test.txt"}}]}}' > /dev/null
    sleep 1
    echo -e "${GREEN}   [OK] Đã dọn dẹp Qdrant vector cũ.${NC}\n"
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

    echo -e "-> Đang bắn API Ingest ($attempt_name) ... "
    local RESPONSE=$(curl -s -X POST http://localhost:8000/ingest/run)
    local JOB_ID=$(echo "$RESPONSE" | grep -o '"job_id":"[^"]*' | grep -o '[^"]*$')

    if [ -z "$JOB_ID" ]; then
        echo -e "${RED}[FAIL] Lỗi lấy job_id! Response: $RESPONSE${NC}"
        exit 1
    fi

    # Polling chờ Job chạy xong
    local max_retries=90
    local attempt=1
    while [ $attempt -le $max_retries ]; do
        local JOB_RES=$(curl -s http://localhost:8000/jobs/$JOB_ID)
        local STATUS=$(echo "$JOB_RES" | grep -o '"status":"[^"]*' | grep -o '[^"]*$')

        if [ "$STATUS" = "succeeded" ]; then
            local PROCESSED=$(echo "$JOB_RES" | grep -o '"docs_processed":[^,]*' | grep -o '[0-9]*' || echo "0")
            local SKIPPED=$(echo "$JOB_RES" | grep -o '"docs_skipped":[^,]*' | grep -o '[0-9]*' || echo "0")
            local UPDATED=$(echo "$JOB_RES" | grep -o '"docs_updated":[^,]*' | grep -o '[0-9]*' || echo "0")

            echo -e "   Thống kê: Processed: $PROCESSED, Skipped: $SKIPPED, Updated: $UPDATED"

            # 🛑 HARD ASSERTIONS TẦNG JOB-STATUS
            if [ "$PROCESSED" != "$expect_processed" ] || [ "$SKIPPED" != "$expect_skipped" ] || [ "$UPDATED" != "$expect_updated" ]; then
                echo -e "${RED}[FAIL] Bắt lỗi TDD: Thống kê không khớp kỳ vọng!${NC}"
                echo -e "   Kỳ vọng -> Processed: $expect_processed, Skipped: $expect_skipped, Updated: $expect_updated"
                echo -e "${RED}   => Logic 3 nhánh của Task 2.4.3 (Skip/Update) chưa được code đúng!${NC}"
                exit 1
            fi

            echo -e "${GREEN}   [PASS] API Job trả về logic đúng.${NC}"
            return 0
        elif [ "$STATUS" = "failed" ]; then
            echo -e "${RED}   [FAIL] Job thất bại! Log: $JOB_RES${NC}"
            exit 1
        fi
        sleep 1
        ((attempt++))
    done

    # Nếu hết vòng lặp 90s mà vẫn chạy
    echo -e "${RED}[FAIL] TIMEOUT: Job vẫn đang chạy sau 90 giây!${NC}"
    echo -e "${RED}   => Không phải lỗi logic. Hệ thống embedding (Ollama) có thể đang bị quá tải hoặc tốn thời gian load model vào VRAM.${NC}"
    exit 1
}

# CHẠY SETUP
setup_env

# -----------------
# KỊCH BẢN 1: TẠO MỚI FILE DÀI (Nhiều Chunk)
# -----------------
echo -e "${YELLOW}=== KỊCH BẢN 1: NẠP LẦN ĐẦU TIÊN ===${NC}"
echo "Đây là file test dài." > "$TEST_FILE"
for i in {1..20}; do
    echo "Dòng $i: Thêm thật nhiều nội dung vào đây để vượt qua giới hạn chunk_size 500 ký tự. Càng dài càng tốt để chắc chắn nó bị cắt thành ít nhất 2 hoặc 3 chunks khác nhau." >> "$TEST_FILE"
done

run_ingest "Lần 1 - Nạp mới" 1 0 0
COUNT_1=$(get_vector_count)
echo "   => Vector count hiện tại trong Qdrant: $COUNT_1"
if [ "$COUNT_1" -lt 2 ]; then
    echo -e "${RED}[FAIL] File dài phải tạo ra >= 2 chunks. Count hiện tại = $COUNT_1${NC}"
    exit 1
fi

# -----------------
# KỊCH BẢN 2: IDEMPOTENCY
# -----------------
echo -e "\n${YELLOW}=== KỊCH BẢN 2: IDEMPOTENCY (HASH TRÙNG) ===${NC}"
run_ingest "Lần 2 - Nạp lại cùng nội dung" 0 1 0
COUNT_2=$(get_vector_count)
echo "   => Vector count hiện tại trong Qdrant: $COUNT_2"
if [ "$COUNT_2" != "$COUNT_1" ]; then
    echo -e "${RED}[FAIL] Vector count thay đổi! Lẽ ra phải bằng $COUNT_1${NC}"
    exit 1
fi

# -----------------
# KỊCH BẢN 3: UPDATE LÀM GIẢM SỐ CHUNK
# -----------------
echo -e "\n${YELLOW}=== KỊCH BẢN 3: UPDATE (LÀM NGẮN FILE ĐỂ XÓA CHUNK CŨ) ===${NC}"
# Delay để đảm bảo ghi file xong hoàn toàn (đồng bộ file system giữa WSL và Docker Volume)
sleep 2
echo "File đã bị làm ngắn lại rất nhiều. Giờ chỉ còn đúng 1 chunk này thôi." > "$TEST_FILE"

run_ingest "Lần 3 - Nạp file bị cắt ngắn" 0 0 1
COUNT_3=$(get_vector_count)
echo "   => Vector count sau update: $COUNT_3"

if [ "$COUNT_3" -ge "$COUNT_1" ]; then
    echo -e "${RED}[FAIL] Bắt lỗi TDD: Qdrant count ($COUNT_3) >= count cũ ($COUNT_1)!${NC}"
    echo -e "${RED}   => Dù đè chunk 0 thành công, nhưng các chunk 1, 2 dư thừa CHƯA BỊ XÓA! Code 2.4.3 thiếu nhánh scroll/delete vectors cũ.${NC}"
    exit 1
fi

echo -e "\n${GREEN}✅ HOÀN TẤT! Bài test E2E siêu khắt khe đã PASS toàn bộ kịch bản!${NC}"
# Lệnh trap 'restore_inbox' EXIT sẽ tự động được gọi ở đây.
