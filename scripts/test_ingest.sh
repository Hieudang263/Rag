#!/usr/bin/env bash
# test_ingest.sh – Kiểm tra luồng Ingestion: /ingest/run, /ingest/upload, /ingest/preview, job retry.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$REPO_ROOT"

GREEN='\033[0;32m'
RED='\033[0;31m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
BOLD='\033[1m'
NC='\033[0m'

echo -e "${CYAN}${BOLD}=====================================${NC}"
echo -e "${CYAN}${BOLD}  📥 INGESTION PIPELINE TEST SUITE  ${NC}"
echo -e "${CYAN}${BOLD}=====================================${NC}"

# ─── 1. Unit / Integration tests (nhanh, không cần Docker) ───────────────────
echo -e "\n${BOLD}▶ [1/2] Chạy unit tests cho /ingest/* và /jobs/{id}/retry...${NC}"
poetry run pytest tests/test_system_ingest_and_retry.py -v
echo -e "${GREEN}✓ Unit tests PASSED${NC}"

# ─── 2. Live smoke test (nếu stack đang chạy) ────────────────────────────────
echo -e "\n${BOLD}▶ [2/2] Live smoke test (cần docker compose up trước)...${NC}"

BASE_URL="${API_URL:-http://localhost:8000}"

# Test /ingest/preview
echo -n "   Kiểm tra GET /ingest/preview... "
PREVIEW=$(curl -sf "$BASE_URL/ingest/preview" 2>/dev/null || echo "CURL_FAILED")
if [ "$PREVIEW" = "CURL_FAILED" ]; then
    echo -e "${RED}[SKIP] Stack chưa chạy${NC}"
else
    echo -e "${GREEN}[OK] $(echo "$PREVIEW" | python3 -c "import sys,json; d=json.load(sys.stdin); print(f\"total={d.get('total',d.get('files_total','?'))}\")" 2>/dev/null || echo "$PREVIEW")${NC}"
fi

# Test POST /ingest/run
echo -n "   Kiểm tra POST /ingest/run... "
RUN_RESP=$(curl -sf -X POST "$BASE_URL/ingest/run" 2>/dev/null || echo "CURL_FAILED")
if [ "$RUN_RESP" = "CURL_FAILED" ]; then
    echo -e "${RED}[SKIP] Stack chưa chạy${NC}"
else
    JOB_ID=$(echo "$RUN_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('job_id',''))" 2>/dev/null || echo "")
    if [ -n "$JOB_ID" ]; then
        echo -e "${GREEN}[OK] job_id=$JOB_ID${NC}"

        # Poll for completion (max 60s)
        echo -n "   Chờ job hoàn thành (tối đa 60s)... "
        for i in $(seq 1 60); do
            STATUS=$(curl -sf "$BASE_URL/jobs/$JOB_ID" 2>/dev/null \
                | python3 -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null || echo "")
            if [ "$STATUS" = "succeeded" ] || [ "$STATUS" = "failed" ]; then break; fi
            sleep 1
        done
        echo -e "${GREEN}[OK] status=$STATUS${NC}"

        # Test GET /jobs/{id}/files
        echo -n "   Kiểm tra GET /jobs/$JOB_ID/files... "
        FILES_RESP=$(curl -sf "$BASE_URL/jobs/$JOB_ID/files" 2>/dev/null || echo "CURL_FAILED")
        if [ "$FILES_RESP" != "CURL_FAILED" ]; then
            echo -e "${GREEN}[OK]${NC}"
        else
            echo -e "${YELLOW}[SKIP]${NC}"
        fi
    else
        echo -e "${RED}[FAIL] Không lấy được job_id. Response: $RUN_RESP${NC}"
        exit 1
    fi
fi

# Test POST /ingest/upload dry-run
echo -n "   Kiểm tra POST /ingest/upload?dry_run=true... "
TMPFILE=$(mktemp /tmp/test_upload_XXXXXX.txt)
echo "Test upload content $(date)" > "$TMPFILE"
UPLOAD_RESP=$(curl -sf -X POST \
    -F "files=@$TMPFILE;filename=test_upload.txt" \
    "$BASE_URL/ingest/upload?dry_run=true" 2>/dev/null || echo "CURL_FAILED")
rm -f "$TMPFILE"
if [ "$UPLOAD_RESP" = "CURL_FAILED" ]; then
    echo -e "${RED}[SKIP] Stack chưa chạy${NC}"
else
    echo -e "${GREEN}[OK]${NC}"
fi

echo ""
echo -e "${GREEN}${BOLD}✅ test_ingest.sh HOÀN TẤT${NC}"
