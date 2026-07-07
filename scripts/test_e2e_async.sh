#!/usr/bin/env bash
set -euo pipefail

# ANSI color codes for a vibrant terminal output
GREEN='\033[0;32m'
RED='\033[0;31m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
MAGENTA='\033[0;35m'
NC='\033[0m' # No Color

echo -e "${CYAN}======================================================${NC}"
echo -e "${CYAN} 🚀 E2E ASYNC INGESTION TEST SUITE (AUTO-POLLING) 🚀 ${NC}"
echo -e "${CYAN}======================================================${NC}\n"

# 0. Prepare test data
echo -n -e "0. Checking Inbox data... "
mkdir -p data/inbox
FILE_COUNT=$(find data/inbox -maxdepth 1 -type f | wc -l)
DUMMY_CREATED=false

if [ "$FILE_COUNT" -eq 0 ]; then
    echo "This is an automated test document from the E2E script." > data/inbox/test_e2e_dummy.txt
    DUMMY_CREATED=true
    echo -e "${YELLOW}[AUTO]${NC} Inbox empty, auto-created dummy file 'test_e2e_dummy.txt'."
else
    echo -e "${GREEN}[OK]${NC} Inbox has ${YELLOW}$FILE_COUNT${NC} file(s) ready for processing."
fi

# 1. Health check
echo -n -e "1. Checking API Health (/health) ... "
if curl -s -f http://localhost:8000/health > /dev/null; then
    echo -e "${GREEN}[PASS]${NC}"
else
    echo -e "${RED}[FAIL]${NC} API is not responding! Ensure docker-compose is running."
    exit 1
fi

# 2. Trigger Ingestion
echo -n -e "2. Triggering Ingestion (/ingest/run) ... "
HTTP_RESPONSE=$(curl -s -w "\n%{http_code}" -X POST http://localhost:8000/ingest/run)
HTTP_BODY=$(echo "$HTTP_RESPONSE" | sed -e '$d')
HTTP_STATUS=$(echo "$HTTP_RESPONSE" | tail -n1)

# Check for Folder Lock mechanism
if [ "$HTTP_STATUS" -eq 409 ]; then
    echo -e "\n${YELLOW}[SKIP]${NC} System returned HTTP 409 Conflict (Folder Locked) 🔒"
    echo -e "${YELLOW}👉 This means another ingestion process is running. Please be patient!${NC}"
    if [ "$DUMMY_CREATED" = true ]; then rm -f data/inbox/test_e2e_dummy.txt; fi
    exit 0
elif [ "$HTTP_STATUS" -ne 202 ] && [ "$HTTP_STATUS" -ne 200 ]; then
    echo -e "${RED}[FAIL]${NC} HTTP Error $HTTP_STATUS: $HTTP_BODY"
    exit 1
fi

# Use Python for 100% reliable JSON parsing
JOB_ID=$(echo "$HTTP_BODY" | python3 -c "import sys, json; print(json.load(sys.stdin).get('job_id', ''))" 2>/dev/null || echo "")

if [ -z "$JOB_ID" ]; then
    echo -e "${RED}[FAIL]${NC} Failed to extract job_id. Raw Response: $HTTP_BODY"
    exit 1
fi

echo -e "${GREEN}[PASS]${NC} (Job ID: ${YELLOW}$JOB_ID${NC})"

# 3. Polling Job Status
echo -e "\n3. Waiting for Celery worker (Polling /jobs/$JOB_ID) ... "
max_retries=60 # 120 seconds timeout
attempt=1

while [ $attempt -le $max_retries ]; do
    JOB_RES=$(curl -s http://localhost:8000/jobs/$JOB_ID)
    STATUS=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('status', ''))" 2>/dev/null || echo "")
    
    if [ "$STATUS" = "succeeded" ]; then
        echo -e "   -> Attempt $attempt: Status = ${GREEN}succeeded${NC} ${GREEN}[PASS]${NC}"
        
        # Extract processed docs count
        PROCESSED=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('docs_processed', 0))")
        
        echo -e "\n${MAGENTA}✨ 🌟 🎊 CONGRATULATIONS! 🎊 🌟 ✨${NC}"
        echo -e "${GREEN}✅ Job completed successfully! Processed ${YELLOW}$PROCESSED${GREEN} file(s) perfectly. 🚀${NC}"
        
        # In ra chi tiết JSON của Job
        echo -e "\n${CYAN}📊 Detailed Job Information:${NC}"
        echo "$JOB_RES" | python3 -m json.tool
        
        # Cleanup dummy file if created by script
        if [ "$DUMMY_CREATED" = true ]; then rm -f data/inbox/test_e2e_dummy.txt; fi
        exit 0
    elif [ "$STATUS" = "failed" ]; then
        echo -e "   -> Attempt $attempt: Status = ${RED}failed${NC} ${RED}[FAIL]${NC}"
        ERR_MSG=$(echo "$JOB_RES" | python3 -c "import sys, json; print(json.load(sys.stdin).get('error_message', 'Unknown error'))")
        echo -e "\n${RED}❌ ERROR: Job failed! Reason: ${YELLOW}$ERR_MSG${NC}"
        
        # In ra chi tiết JSON của Job để dễ debug
        echo -e "\n${CYAN}📊 Detailed Job Information:${NC}"
        echo "$JOB_RES" | python3 -m json.tool
        
        # Cleanup dummy file if created by script
        if [ "$DUMMY_CREATED" = true ]; then rm -f data/inbox/test_e2e_dummy.txt; fi
        exit 1
    else
        echo -e "   -> Attempt $attempt: Status = ${CYAN}$STATUS${NC} ... waiting 2s"
    fi
    
    sleep 2
    ((attempt++))
done

echo -e "\n${RED}❌ ERROR: Timeout! Job did not complete after $max_retries attempts. ⏳${NC}"
if [ "$DUMMY_CREATED" = true ]; then rm -f data/inbox/test_e2e_dummy.txt; fi
exit 1
