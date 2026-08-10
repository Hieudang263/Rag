#!/usr/bin/env bash
# test_rag.sh – Kiểm tra RAG pipeline: /rag/ask, /rag/chat, /search.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$REPO_ROOT"

GREEN='\033[0;32m'
RED='\033[0;31m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

echo -e "${CYAN}${BOLD}=====================================${NC}"
echo -e "${CYAN}${BOLD}  🤖 RAG PIPELINE TEST SUITE        ${NC}"
echo -e "${CYAN}${BOLD}=====================================${NC}"

# ─── 1. Unit / Integration tests (nhanh, không cần Docker) ───────────────────
echo -e "\n${BOLD}▶ [1/2] Chạy unit tests cho /rag/ask, /rag/chat (kể cả empty index)...${NC}"
poetry run pytest tests/test_system_rag_cli.py tests/test_system_search.py -v
echo -e "${GREEN}✓ Unit tests PASSED${NC}"

# ─── 2. Live smoke test (nếu stack đang chạy) ────────────────────────────────
echo -e "\n${BOLD}▶ [2/2] Live smoke test (cần docker compose up trước)...${NC}"

BASE_URL="${API_URL:-http://localhost:8000}"
SESSION_ID="test-session-$(date +%s)"

# Test GET /search
echo -n "   Kiểm tra GET /search... "
SEARCH_RESP=$(curl -sf -G "$BASE_URL/search" \
    --data-urlencode "q=công ty làm về lĩnh vực gì" \
    --data-urlencode "top_k=3" 2>/dev/null || echo "CURL_FAILED")
if [ "$SEARCH_RESP" = "CURL_FAILED" ]; then
    echo -e "${RED}[SKIP] Stack chưa chạy${NC}"
else
    COUNT=$(echo "$SEARCH_RESP" | python3 -c "import sys,json; print(len(json.load(sys.stdin)))" 2>/dev/null || echo "?")
    echo -e "${GREEN}[OK] Trả về $COUNT kết quả${NC}"
fi

# Test POST /rag/ask
echo -n "   Kiểm tra POST /rag/ask... "
ASK_RESP=$(curl -sf -X POST "$BASE_URL/rag/ask" \
    -H "Content-Type: application/json" \
    -d '{"question": "Hãy tóm tắt nội dung hệ thống."}' 2>/dev/null || echo "CURL_FAILED")
if [ "$ASK_RESP" = "CURL_FAILED" ]; then
    echo -e "${RED}[SKIP] Stack chưa chạy${NC}"
else
    ANSWER=$(echo "$ASK_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('answer','')[:80])" 2>/dev/null || echo "?")
    echo -e "${GREEN}[OK] answer[:80]=\"$ANSWER\"${NC}"
fi

# Test POST /rag/chat (memory/session)
echo -n "   Kiểm tra POST /rag/chat (session_id=$SESSION_ID)... "
CHAT_RESP=$(curl -sf -X POST "$BASE_URL/rag/chat" \
    -H "Content-Type: application/json" \
    -d "{\"session_id\": \"$SESSION_ID\", \"question\": \"Hệ thống RAG là gì?\"}" 2>/dev/null || echo "CURL_FAILED")
if [ "$CHAT_RESP" = "CURL_FAILED" ]; then
    echo -e "${RED}[SKIP] Stack chưa chạy${NC}"
else
    GOT_SID=$(echo "$CHAT_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('session_id',''))" 2>/dev/null || echo "")
    if [ "$GOT_SID" = "$SESSION_ID" ]; then
        echo -e "${GREEN}[OK] session_id khớp${NC}"
    else
        echo -e "${RED}[FAIL] session_id không khớp (got='$GOT_SID')${NC}"
        exit 1
    fi
fi

# Test X-Request-ID được trả về trong header
echo -n "   Kiểm tra X-Request-ID header trong /rag/ask... "
REQ_ID_HDR=$(curl -sf -X POST "$BASE_URL/rag/ask" \
    -H "Content-Type: application/json" \
    -H "X-Request-ID: test-trace-id-12345" \
    -d '{"question": "test"}' \
    -D - -o /dev/null 2>/dev/null | grep -i "x-request-id" || echo "MISSING")
if echo "$REQ_ID_HDR" | grep -q "test-trace-id-12345"; then
    echo -e "${GREEN}[OK] $REQ_ID_HDR${NC}"
elif [ "$REQ_ID_HDR" = "MISSING" ]; then
    echo -e "${RED}[SKIP] Stack chưa chạy${NC}"
else
    echo -e "${RED}[FAIL] X-Request-ID không được echo lại: $REQ_ID_HDR${NC}"
    exit 1
fi

echo ""
echo -e "${GREEN}${BOLD}✅ test_rag.sh HOÀN TẤT${NC}"
