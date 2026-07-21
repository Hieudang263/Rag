#!/usr/bin/env bash
#
# test_rag_empty_index.sh
# Verify task 3.4.1: POST /rag/ask khi index rỗng -> HTTP 200, không gọi LLM,
# trả về message hướng dẫn ingest.
#
# Usage:
#   ./test_rag_empty_index.sh
#   API_URL=http://localhost:8000 ./test_rag_empty_index.sh
#
# Yêu cầu: curl. jq là optional (script vẫn chạy được nếu thiếu, chỉ in raw JSON).

set -uo pipefail

API_URL="${API_URL:-http://localhost:8000}"
ENDPOINT="${API_URL}/rag/ask"
QUESTION="Tài liệu này nói về gì?"

PASS=0
FAIL=0

log_pass() { echo "  [PASS] $1"; PASS=$((PASS + 1)); }
log_fail() { echo "  [FAIL] $1"; FAIL=$((FAIL + 1)); }

has_jq() { command -v jq >/dev/null 2>&1; }

echo "== Test 3.4.1: Graceful empty-index cho POST /rag/ask =="
echo "Endpoint: $ENDPOINT"
echo

# ---------------------------------------------------------------------------
# Test case: gọi /rag/ask khi collection rỗng (hoặc chưa tồn tại)
# ---------------------------------------------------------------------------
echo "--- Case: index rỗng ---"

RESPONSE_FILE=$(mktemp)
HTTP_STATUS=$(curl -s -o "$RESPONSE_FILE" -w "%{http_code}" -X POST "$ENDPOINT" \
    -H "Content-Type: application/json" \
    -d "{\"question\": \"${QUESTION}\"}")

BODY=$(cat "$RESPONSE_FILE")
rm -f "$RESPONSE_FILE"

echo "HTTP status: $HTTP_STATUS"
echo "Body: $BODY"
echo

# 1) Kiểm tra status code phải là 200 (không phải 404/500)
if [ "$HTTP_STATUS" = "200" ]; then
    log_pass "HTTP status = 200"
else
    log_fail "HTTP status = $HTTP_STATUS (expected 200)"
fi

# 2) Kiểm tra confidence = "no_data"
if has_jq; then
    CONFIDENCE=$(echo "$BODY" | jq -r '.confidence // empty')
    SOURCES_LEN=$(echo "$BODY" | jq '.sources | length' 2>/dev/null || echo "-1")
    ANSWER=$(echo "$BODY" | jq -r '.answer // empty')

    if [ "$CONFIDENCE" = "no_data" ]; then
        log_pass "confidence = 'no_data'"
    else
        log_fail "confidence = '$CONFIDENCE' (expected 'no_data')"
    fi

    # 3) Kiểm tra sources rỗng
    if [ "$SOURCES_LEN" = "0" ]; then
        log_pass "sources = [] (rỗng)"
    else
        log_fail "sources length = $SOURCES_LEN (expected 0)"
    fi

    # 4) Kiểm tra answer có message hướng dẫn, không phải câu trả lời LLM thật
    if echo "$ANSWER" | grep -qi "ingest"; then
        log_pass "answer chứa hướng dẫn ingest: \"$ANSWER\""
    else
        log_fail "answer không có hướng dẫn ingest: \"$ANSWER\""
    fi
else
    echo "  (jq không có sẵn — bỏ qua check field-level, chỉ check HTTP status ở trên)"
fi

# ---------------------------------------------------------------------------
echo
echo "== Kết quả: $PASS passed, $FAIL failed =="

if [ "$FAIL" -gt 0 ]; then
    exit 1
fi
exit 0
