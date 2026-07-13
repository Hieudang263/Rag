#!/usr/bin/env bash
# Contract test: POST /ingest/run -> poll GET /jobs/{id} đến succeeded ->
# GET /search?q=... -> assert kết quả không rỗng.
#
# Viết dạng hàm để dễ mở rộng: thêm 1 check mới = thêm 1 hàm + gọi trong main().
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8000}"
SEARCH_QUERY="${SEARCH_QUERY:-ingestion pipeline}"
MAX_RETRIES="${MAX_RETRIES:-60}"   # 60 x 2s = 120s timeout chờ job
POLL_INTERVAL="${POLL_INTERVAL:-2}"

RED='\033[0;31m'
GREEN='\033[0;32m'
NC='\033[0m'

fail() {
    echo -e "${RED}[FAIL]${NC} $1" >&2
    exit 1
}

json_get() {
    # json_get <json_string> <key> -> in ra giá trị (chuỗi) của key top-level, hoặc rỗng.
    python3 -c "import sys, json; print(json.loads(sys.argv[1]).get(sys.argv[2], ''))" "$1" "$2" 2>/dev/null || echo ""
}

trigger_ingest() {
    echo "1) POST ${BASE_URL}/ingest/run ..."
    local resp status body
    resp=$(curl -s -w "\n%{http_code}" -X POST "${BASE_URL}/ingest/run")
    body=$(echo "$resp" | sed -e '$d')
    status=$(echo "$resp" | tail -n1)

    if [ "$status" = "409" ]; then
        fail "Folder đang bị lock bởi job khác (HTTP 409). Hãy đợi job hiện tại xong rồi thử lại."
    fi
    if [ "$status" != "200" ] && [ "$status" != "202" ]; then
        fail "POST /ingest/run trả về HTTP $status. Body: $body"
    fi

    JOB_ID=$(json_get "$body" "job_id")
    if [ -z "$JOB_ID" ]; then
        fail "Không lấy được job_id từ response: $body"
    fi
    echo "   -> job_id=$JOB_ID"
}

poll_job_until_succeeded() {
    echo "2) Polling GET ${BASE_URL}/jobs/${JOB_ID} ..."
    local attempt=1 job_status job_res
    while [ "$attempt" -le "$MAX_RETRIES" ]; do
        job_res=$(curl -s "${BASE_URL}/jobs/${JOB_ID}")
        job_status=$(json_get "$job_res" "status")

        case "$job_status" in
            succeeded)
                echo "   -> status=succeeded (attempt $attempt)"
                return 0
                ;;
            failed)
                local err_msg
                err_msg=$(json_get "$job_res" "error_message")
                fail "Job $JOB_ID thất bại: ${err_msg:-unknown error}"
                ;;
            *)
                echo "   -> attempt $attempt: status=${job_status:-unknown}, chờ ${POLL_INTERVAL}s..."
                ;;
        esac
        sleep "$POLL_INTERVAL"
        attempt=$((attempt + 1))
    done
    fail "Timeout: job $JOB_ID không xong sau $((MAX_RETRIES * POLL_INTERVAL))s."
}

run_search_and_assert_non_empty() {
    echo "3) GET ${BASE_URL}/search?q=... ..."
    local resp status body count
    resp=$(curl -s -w "\n%{http_code}" -G "${BASE_URL}/search" --data-urlencode "q=${SEARCH_QUERY}")
    body=$(echo "$resp" | sed -e '$d')
    status=$(echo "$resp" | tail -n1)

    if [ "$status" != "200" ]; then
        fail "GET /search trả về HTTP $status. Body: $body"
    fi

    count=$(python3 -c "import sys, json; print(len(json.loads(sys.argv[1])))" "$body" 2>/dev/null || echo "-1")
    if [ "$count" = "-1" ]; then
        fail "Response /search không phải JSON array hợp lệ: $body"
    fi
    if [ "$count" -eq 0 ]; then
        fail "Mảng kết quả /search rỗng cho query '${SEARCH_QUERY}'."
    fi
    echo "   -> nhận được $count kết quả"
}

main() {
    trigger_ingest
    poll_job_until_succeeded
    run_search_and_assert_non_empty

    echo -e "${GREEN}INGEST+SEARCH TEST PASSED${NC}"
    exit 0
}

main
