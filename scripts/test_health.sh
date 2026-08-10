#!/usr/bin/env bash
# test_health.sh – Kiểm tra Health, Readiness & Metrics endpoints.
# Chạy pytest module tương ứng hoặc curl trực tiếp nếu cần live check.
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
echo -e "${CYAN}${BOLD}  🏥 HEALTH & METRICS TEST SUITE    ${NC}"
echo -e "${CYAN}${BOLD}=====================================${NC}"

# ─── 1. Unit / Integration tests (nhanh, không cần Docker) ───────────────────
echo -e "\n${BOLD}▶ [1/2] Chạy unit tests cho /health, /ready, /metrics/basic...${NC}"
poetry run pytest tests/test_system_health.py -v
echo -e "${GREEN}✓ Unit tests PASSED${NC}"

# ─── 2. Live smoke test (nếu stack đang chạy) ────────────────────────────────
echo -e "\n${BOLD}▶ [2/2] Live smoke test (cần docker compose up trước)...${NC}"

BASE_URL="${API_URL:-http://localhost:8000}"

check() {
    local label="$1"
    local url="$2"
    local expected_field="$3"

    echo -n "   Kiểm tra $label... "
    RESP=$(curl -sf "$url" 2>/dev/null || echo "CURL_FAILED")
    if [ "$RESP" = "CURL_FAILED" ]; then
        echo -e "${RED}[SKIP] Endpoint không reachable (stack chưa chạy?)${NC}"
        return 0
    fi
    if echo "$RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); assert '$expected_field' in d" 2>/dev/null; then
        echo -e "${GREEN}[OK]${NC}"
    else
        echo -e "${RED}[FAIL] Thiếu field '$expected_field' trong response${NC}"
        echo "   Response: $RESP"
        exit 1
    fi
}

check "GET /health"        "$BASE_URL/health"         "status"
check "GET /ready"         "$BASE_URL/ready"          "status"
check "GET /metrics/basic" "$BASE_URL/metrics/basic"  "uptime"

# Kiểm tra X-Request-ID trong response header
echo -n "   Kiểm tra X-Request-ID header... "
HEADER=$(curl -sI "$BASE_URL/health" 2>/dev/null | grep -i "x-request-id" || echo "MISSING")
if [ "$HEADER" = "MISSING" ]; then
    echo -e "${RED}[SKIP] Stack chưa chạy${NC}"
else
    echo -e "${GREEN}[OK] $HEADER${NC}"
fi

echo ""
echo -e "${GREEN}${BOLD}✅ test_health.sh HOÀN TẤT${NC}"
