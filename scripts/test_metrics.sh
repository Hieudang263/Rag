#!/usr/bin/env bash
#
# scripts/test_metrics.sh
# Test contract cho GET /metrics/basic (task 3.5.1)
#
# Cách chạy:
#   chmod +x scripts/test_metrics.sh
#   ./scripts/test_metrics.sh
#
# Biến môi trường tùy chỉnh (đều có giá trị mặc định hợp lý):
#   BASE_URL=http://localhost:8000
#   QDRANT_URL=http://localhost:6333
#   COLLECTION_NAME=documents
#   SKIP_FAILURE_DRILL=1     -> bỏ qua Test 5 (không tự stop/start container Qdrant)
#
# Yêu cầu: curl, python3, docker compose (chỉ cần cho Test 5)

set -uo pipefail

BASE_URL="${BASE_URL:-http://localhost:8000}"
QDRANT_URL="${QDRANT_URL:-http://localhost:6333}"
COLLECTION="${COLLECTION_NAME:-documents}"
SKIP_FAILURE_DRILL="${SKIP_FAILURE_DRILL:-0}"

PASS=0
FAIL=0

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[0;33m'
NC='\033[0m'

pass() { echo -e "${GREEN}[PASS]${NC} $1"; PASS=$((PASS+1)); }
fail() { echo -e "${RED}[FAIL]${NC} $1"; FAIL=$((FAIL+1)); }
info() { echo -e "${YELLOW}[INFO]${NC} $1"; }

# Lấy 1 field từ chuỗi JSON, in rỗng nếu thiếu/lỗi parse
json_get() {
  python3 -c "
import json, sys
try:
    d = json.loads(sys.argv[1])
    v = d.get(sys.argv[2])
    print('' if v is None else v)
except Exception:
    print('')
" "$1" "$2" 2>/dev/null
}

echo "===================================="
echo " Test /metrics/basic - task 3.5.1"
echo " BASE_URL=$BASE_URL"
echo "===================================="
echo ""

# ---------------------------------------------------------------
echo "== Test 1: response có đủ 6 trường bắt buộc =="
resp=$(curl -s "$BASE_URL/metrics/basic")
required_fields=(uptime total_requests error_requests error_rate last_ingest_job_status vectors_count)
missing=0
for f in "${required_fields[@]}"; do
  has_key=$(python3 -c "
import json, sys
try:
    d = json.loads(sys.argv[1])
    print('OK' if sys.argv[2] in d else 'MISSING')
except Exception:
    print('PARSE_ERROR')
" "$resp" "$f")
  if [ "$has_key" != "OK" ]; then
    fail "Thiếu hoặc parse lỗi trường '$f' ($has_key)"
    missing=1
  fi
done
[ $missing -eq 0 ] && pass "Đủ 6 trường: ${required_fields[*]}"

# ---------------------------------------------------------------
echo ""
echo "== Test 2: total_requests tăng theo traffic =="
before=$(json_get "$(curl -s "$BASE_URL/metrics/basic")" total_requests)
curl -s "$BASE_URL/health" > /dev/null
curl -s "$BASE_URL/health" > /dev/null
curl -s "$BASE_URL/health" > /dev/null
after=$(json_get "$(curl -s "$BASE_URL/metrics/basic")" total_requests)

if [ -n "$before" ] && [ -n "$after" ] && [ "$after" -gt "$before" ] 2>/dev/null; then
  pass "total_requests tăng sau traffic ($before -> $after)"
else
  fail "total_requests không tăng như kỳ vọng ($before -> $after)"
fi

# ---------------------------------------------------------------
echo ""
echo "== Test 3: error_requests / error_rate tính đúng khi có lỗi 4xx =="
before_json=$(curl -s "$BASE_URL/metrics/basic")
before_err=$(json_get "$before_json" error_requests)

curl -s -o /dev/null "$BASE_URL/duong-dan-khong-ton-tai-$$"

after_json=$(curl -s "$BASE_URL/metrics/basic")
after_err=$(json_get "$after_json" error_requests)
after_total=$(json_get "$after_json" total_requests)
after_rate=$(json_get "$after_json" error_rate)

if [ -n "$after_err" ] && [ -n "$before_err" ] && [ "$after_err" -gt "$before_err" ] 2>/dev/null; then
  pass "error_requests tăng sau request lỗi ($before_err -> $after_err)"
else
  fail "error_requests không tăng sau request lỗi ($before_err -> $after_err)"
fi

if [ -n "$after_total" ] && [ "$after_total" != "0" ]; then
  expected_rate=$(python3 -c "print(round($after_err/$after_total, 4))")
  if [ "$after_rate" == "$expected_rate" ]; then
    pass "error_rate tính đúng ($after_rate)"
  else
    fail "error_rate sai: server trả $after_rate, tính tay ra $expected_rate"
  fi
else
  fail "Không tính được error_rate kỳ vọng (total_requests=0?)"
fi

# ---------------------------------------------------------------
echo ""
echo "== Test 4: vectors_count khớp số point thật trong Qdrant =="
qdrant_resp=$(curl -s "$QDRANT_URL/collections/$COLLECTION")
qdrant_points=$(python3 -c "
import json, sys
try:
    d = json.loads(sys.argv[1])
    print(d.get('result', {}).get('points_count', -1))
except Exception:
    print(-1)
" "$qdrant_resp")

metrics_vc=$(json_get "$(curl -s "$BASE_URL/metrics/basic")" vectors_count)

if [ "$qdrant_points" == "-1" ]; then
  fail "Không lấy được points_count từ Qdrant để đối chiếu (Qdrant có đang chạy, collection '$COLLECTION' có tồn tại không?)"
elif [ "$metrics_vc" == "$qdrant_points" ]; then
  pass "vectors_count khớp Qdrant thật ($metrics_vc)"
else
  fail "vectors_count lệch: /metrics/basic báo '$metrics_vc', Qdrant thật là '$qdrant_points'"
fi

# ---------------------------------------------------------------
echo ""
echo "== Test 5: graceful khi Qdrant down (không crash 500, vectors_count = null) =="
if [ "$SKIP_FAILURE_DRILL" == "1" ]; then
  info "Bỏ qua (SKIP_FAILURE_DRILL=1)"
elif ! command -v docker >/dev/null 2>&1; then
  info "Bỏ qua - không tìm thấy docker CLI"
else
  docker compose stop qdrant > /dev/null 2>&1
  sleep 2

  http_code=$(curl -s -o /tmp/metrics_down_$$.json -w "%{http_code}" "$BASE_URL/metrics/basic")
  down_vc=$(json_get "$(cat /tmp/metrics_down_$$.json)" vectors_count)
  rm -f /tmp/metrics_down_$$.json

  if [ "$http_code" == "200" ]; then
    pass "Endpoint không crash khi Qdrant down (HTTP $http_code)"
  else
    fail "Endpoint trả HTTP $http_code khi Qdrant down (kỳ vọng 200, không được crash)"
  fi

  if [ -z "$down_vc" ]; then
    pass "vectors_count = null khi Qdrant không reachable"
  else
    fail "vectors_count không phải null khi Qdrant down (giá trị nhận được: '$down_vc')"
  fi

  docker compose start qdrant > /dev/null 2>&1
  info "Đã start lại Qdrant, đợi vài giây để healthy..."
  sleep 5
fi

# ---------------------------------------------------------------
echo ""
echo "== Test 6: /metrics (Prometheus) không bị đè bởi /metrics/basic =="
prom_code=$(curl -s -o /tmp/metrics_prom_$$.json -w "%{http_code}" "$BASE_URL/metrics")
prom_body=$(cat /tmp/metrics_prom_$$.json 2>/dev/null)
rm -f /tmp/metrics_prom_$$.json

if [ "$prom_code" == "404" ]; then
  info "Bỏ qua - /metrics chưa được implement (task 4.4b có thể chưa làm)"
elif [ "$prom_code" == "200" ]; then
  is_json=$(python3 -c "
import json, sys
try:
    json.loads(sys.argv[1])
    print('yes')
except Exception:
    print('no')
" "$prom_body")
  if [ "$is_json" == "yes" ]; then
    fail "/metrics trả JSON giống /metrics/basic — nghi ngờ bị đè path hoặc chưa đúng format Prometheus"
  else
    pass "/metrics trả format khác /metrics/basic (không đè path)"
  fi
else
  fail "/metrics trả HTTP $prom_code không mong đợi"
fi

# ---------------------------------------------------------------
echo ""
echo "===================================="
echo " Kết quả: $PASS passed, $FAIL failed"
echo "===================================="

[ $FAIL -eq 0 ] && exit 0 || exit 1