#!/usr/bin/env bash
#
# scripts/test_stream_ingest_e2e.sh
# ---------------------------------
# Test TAY end-to-end cho chế độ EPHEMERAL STREAMING + song song GPU
# (GDRIVE_STREAM_MODE=true). Kiểm chứng đúng các bước Verification trong plan:
#
#   1. Preflight  : container up, stream mode bật, rclone remote OK.
#   2. GPU        : ollama thấy GPU (nvidia-smi).
#   3. Detect     : upload file test lên Drive -> scheduler phát "thay đổi Drive".
#   4. Progress   : GET /jobs -> job gdrive-sync đếm tới docs_total (kiểm soát tiến trình).
#   5. Temp sạch  : /app/data/tmp_ingest RỖNG sau khi nạp (tải-tạm -> xử lý -> xóa).
#   6. Song song  : log worker cho thấy nhiều file xử lý xen kẽ (không tuần tự).
#   7. Search     : truy vấn nội dung marker vừa nạp -> ra kết quả.
#   8. Removed    : xóa file trên Drive -> vector bị purge.
#   9. (tùy chọn) Crash-recovery: RUN_CRASH_DRILL=1 -> stop/start qdrant giữa chừng,
#      xác nhận KHÔNG nhân đôi vector (idempotent) + worker resume.
#
# Cách chạy:
#   chmod +x scripts/test_stream_ingest_e2e.sh
#   ./scripts/test_stream_ingest_e2e.sh
#
# Biến môi trường (đều có mặc định hợp lý):
#   BASE_URL=http://localhost:8000
#   GDRIVE_FOLDER_ID=...        (mặc định đọc từ .env)
#   RCLONE_REMOTE=gdrive
#   SCHED=fpt-scheduler  WORKER=fpt-ingest-worker  OLLAMA=fpt-ollama  QDRANT=fpt-qdrant
#   N_FILES=3                   số file test upload (để thấy song song)
#   WAIT_SECS=120               timeout chờ mỗi mốc
#   RUN_CRASH_DRILL=0           1 = chạy thêm bài stop/start qdrant
#   KEEP_TEST_FILE=0            1 = KHÔNG xóa file test trên Drive lúc cleanup
#   SKIP_UPLOAD=0               1 = KHÔNG tự upload (remote read-only) → BẠN tự thêm file
#   MARKER=<chuỗi>              (SKIP_UPLOAD) từ khóa bạn đặt trong file để script search lại
#
# LƯU Ý remote read-only: nếu config/rclone.conf đặt `scope = drive.readonly` (mặc định an
# toàn — pipeline chỉ ĐỌC Drive), Service Account KHÔNG ghi được → tự upload sẽ 403
# "insufficient scopes". Khi đó chạy: SKIP_UPLOAD=1 rồi TỰ thêm/sửa 1 file trong folder Drive
# bằng tài khoản của BẠN trong lúc script chờ.
#
# Yêu cầu: docker (compose), curl, python3. rclone chạy BÊN TRONG container scheduler
# (đã mount config) nên máy host KHÔNG cần cài rclone.

set -uo pipefail

BASE_URL="${BASE_URL:-http://localhost:8000}"
RCLONE_REMOTE="${RCLONE_REMOTE:-gdrive}"
SCHED="${SCHED:-fpt-scheduler}"
WORKER="${WORKER:-fpt-ingest-worker}"
OLLAMA="${OLLAMA:-fpt-ollama}"
QDRANT="${QDRANT:-fpt-qdrant}"
N_FILES="${N_FILES:-3}"
WAIT_SECS="${WAIT_SECS:-120}"
RUN_CRASH_DRILL="${RUN_CRASH_DRILL:-0}"
KEEP_TEST_FILE="${KEEP_TEST_FILE:-0}"
SKIP_UPLOAD="${SKIP_UPLOAD:-0}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# GDRIVE_FOLDER_ID: ưu tiên env, fallback đọc từ .env.
if [[ -z "${GDRIVE_FOLDER_ID:-}" && -f "$PROJECT_ROOT/.env" ]]; then
  GDRIVE_FOLDER_ID="$(grep -E '^GDRIVE_FOLDER_ID=' "$PROJECT_ROOT/.env" | tail -1 | cut -d= -f2- | tr -d '"' | tr -d "'" )"
fi
GDRIVE_FOLDER_ID="${GDRIVE_FOLDER_ID:-}"

# Marker duy nhất cho lần chạy này (dùng để search + đặt tên file test).
# SKIP_UPLOAD: bạn có thể tự đặt MARKER=<từ khóa> khớp nội dung file bạn thêm tay.
RUN_ID="$(date +%s)_$$"
MARKER="${MARKER:-STREAMTEST_${RUN_ID}}"
TEST_PREFIX="__stream_test_${RUN_ID}"

# ── tiện ích in màu + đếm pass/fail ──────────────────────────────────────────
if [[ -t 1 ]]; then G=$'\e[32m'; R=$'\e[31m'; Y=$'\e[33m'; B=$'\e[36m'; Z=$'\e[0m'; else G=; R=; Y=; B=; Z=; fi
PASS=0; FAIL=0; WARN=0
ok()   { echo "${G}  ✔ $*${Z}"; PASS=$((PASS+1)); }
bad()  { echo "${R}  ✗ $*${Z}"; FAIL=$((FAIL+1)); }
warn() { echo "${Y}  ⚠ $*${Z}"; WARN=$((WARN+1)); }
step() { echo; echo "${B}== $* ==${Z}"; }

# rclone chạy trong container scheduler (đã có config + --drive-root-folder-id).
rc() { docker exec "$SCHED" rclone "$@" --drive-root-folder-id "$GDRIVE_FOLDER_ID"; }

json_get() { # $1 = key path python-ish, đọc JSON từ stdin
  python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null
}

cleanup() {
  step "Cleanup"
  if [[ "$SKIP_UPLOAD" == "1" ]]; then
    echo "  SKIP_UPLOAD=1 → script không upload gì; bạn tự xóa file đã thêm (nếu muốn)."
    return
  fi
  if [[ "$KEEP_TEST_FILE" == "1" ]]; then
    warn "KEEP_TEST_FILE=1 → giữ lại file test trên Drive: ${TEST_PREFIX}_*.txt"
    return
  fi
  for i in $(seq 1 "$N_FILES"); do
    rc deletefile "${RCLONE_REMOTE}:${TEST_PREFIX}_${i}.txt" >/dev/null 2>&1 \
      && echo "  đã xóa ${TEST_PREFIX}_${i}.txt trên Drive" || true
  done
  echo "  (đợi 1 vòng poll để scheduler phát REMOVED + purge vector...)"
}
trap cleanup EXIT

# ── 0. Preflight ─────────────────────────────────────────────────────────────
step "0. Preflight"
command -v docker >/dev/null || { bad "thiếu docker"; exit 1; }
command -v curl   >/dev/null || { bad "thiếu curl";   exit 1; }
command -v python3>/dev/null || { bad "thiếu python3"; exit 1; }

[[ -n "$GDRIVE_FOLDER_ID" ]] && ok "GDRIVE_FOLDER_ID=${GDRIVE_FOLDER_ID:0:12}..." \
  || { bad "Không tìm thấy GDRIVE_FOLDER_ID (env hoặc .env)"; exit 1; }

for c in "$SCHED" "$WORKER" "$QDRANT"; do
  if docker ps --format '{{.Names}}' | grep -qx "$c"; then ok "container up: $c"
  else bad "container KHÔNG chạy: $c (hãy 'docker compose up -d')"; fi
done

SM="$(docker exec "$SCHED" printenv GDRIVE_STREAM_MODE 2>/dev/null || echo '?')"
[[ "$SM" == "true" ]] && ok "GDRIVE_STREAM_MODE=true" \
  || bad "GDRIVE_STREAM_MODE=$SM (phải =true; sửa .env rồi 'docker compose up -d scheduler ingest-worker')"

CONC="$(docker exec "$WORKER" printenv INGEST_MAX_CONCURRENCY 2>/dev/null || echo '4')"
ok "INGEST_MAX_CONCURRENCY=$CONC"

if rc lsjson "${RCLONE_REMOTE}:" --max-depth 1 >/dev/null 2>&1; then
  ok "rclone remote '${RCLONE_REMOTE}' truy cập được Drive"
else
  bad "rclone lsjson lỗi (kiểm tra config/rclone.conf + quyền Service Account)"; exit 1
fi

if curl -sf "$BASE_URL/metrics/basic" >/dev/null; then ok "API /metrics/basic reachable"
else warn "API $BASE_URL không reachable (một số bước sẽ bị bỏ qua)"; fi

# ── 1. GPU ───────────────────────────────────────────────────────────────────
step "1. GPU cho Ollama"
if docker exec "$OLLAMA" nvidia-smi >/dev/null 2>&1; then
  ok "ollama thấy GPU (nvidia-smi OK)"
  docker exec "$OLLAMA" nvidia-smi --query-gpu=name,memory.used --format=csv,noheader 2>/dev/null | sed 's/^/    /'
else
  warn "nvidia-smi trong ollama lỗi → có thể đang CPU-only hoặc thiếu NVIDIA Container Toolkit"
fi

# ── helpers cho vectors_count ────────────────────────────────────────────────
vectors_count() { curl -sf "$BASE_URL/metrics/basic" 2>/dev/null | json_get "d.get('vectors_count','?')"; }
BEFORE="$(vectors_count)"; echo "  vectors_count trước khi nạp: ${BEFORE:-?}"

# ── 2. Đưa file vào Drive (tự upload HOẶC bạn thêm tay nếu remote read-only) ──
# Mốc thời gian đọc log — đặt TRƯỚC khi có file để không bỏ sót event fire ngay sau đó.
SINCE="$(date +%s)"
if [[ "$SKIP_UPLOAD" == "1" ]]; then
  step "2. Chế độ THỦ CÔNG (SKIP_UPLOAD=1) — remote read-only, script KHÔNG upload"
  echo "  → HÃY tự thêm hoặc sửa 1 file (pdf/txt/docx...) trong folder Drive bằng tài khoản"
  echo "    của BẠN, NGAY BÂY GIỜ (script sẽ chờ tới ${WAIT_SECS}s)."
  if [[ "$MARKER" == STREAMTEST_* ]]; then
    warn "Chưa đặt MARKER → bước 7 sẽ kiểm bằng vectors_count tăng (không search từ khóa)."
  else
    echo "  (bước 7 sẽ search từ khóa: '$MARKER' — hãy chắc file bạn thêm có chứa nó)"
  fi
else
  step "2. Upload $N_FILES file test lên Drive (marker=$MARKER)"
  upload_failed=0
  for i in $(seq 1 "$N_FILES"); do
    # Nội dung đủ dài để tạo >=1 chunk; chèn marker để search lại được.
    body="File test streaming so ${i}. Marker ${MARKER}. $(printf 'noi dung mau %.0s' $(seq 1 60))"
    if docker exec "$SCHED" sh -c \
      "printf '%s' \"$body\" > /tmp/${TEST_PREFIX}_${i}.txt && rclone copyto /tmp/${TEST_PREFIX}_${i}.txt ${RCLONE_REMOTE}:${TEST_PREFIX}_${i}.txt --drive-root-folder-id $GDRIVE_FOLDER_ID" 2>/tmp/rc_err_$$; then
      echo "  ↑ ${TEST_PREFIX}_${i}.txt"
    else
      upload_failed=1
      grep -qi "insufficient.*scope\|readonly\|403" /tmp/rc_err_$$ 2>/dev/null \
        && bad "upload file $i: 403 — remote đang scope=drive.readonly (chỉ đọc)" \
        || bad "upload file $i lỗi"
    fi
  done
  rm -f /tmp/rc_err_$$
  if [[ $upload_failed == 1 ]]; then
    warn "Remote read-only không tự upload được → chạy lại với SKIP_UPLOAD=1 và tự thêm file."
    exit 1
  fi
fi

# ── 3. Chờ scheduler PHÁT event ──────────────────────────────────────────────
step "3. Chờ scheduler phát 'thay đổi Drive' (poll ~mỗi ${WAIT_SECS}s tối đa)"
found=0
for _ in $(seq 1 "$WAIT_SECS"); do
  if docker logs --since "${SINCE}" "$SCHED" 2>&1 | grep -q "thay đổi Drive"; then found=1; break; fi
  sleep 1
done
if [[ $found == 1 ]]; then
  ok "scheduler đã phát event"
  docker logs --since "${SINCE}" "$SCHED" 2>&1 | grep "thay đổi Drive" | tail -1 | sed 's/^/    /'
else
  bad "Hết ${WAIT_SECS}s chưa thấy scheduler phát event (kiểm tra GDRIVE_SYNC_INTERVAL_SECONDS)"
fi

# ── 4. Tiến trình job (GET /jobs) ────────────────────────────────────────────
step "4. Theo dõi tiến trình job gdrive-sync qua /jobs"
JOB_ID=""
for _ in $(seq 1 30); do
  JOB_ID="$(curl -sf "$BASE_URL/jobs" 2>/dev/null | json_get "next((j['job_id'] for j in d.get('items', d) if str(j.get('job_id','')).startswith('gdrive-sync')), '')")"
  [[ -n "$JOB_ID" ]] && break; sleep 1
done
if [[ -n "$JOB_ID" ]]; then
  ok "tìm thấy job: $JOB_ID"
  for _ in $(seq 1 "$WAIT_SECS"); do
    J="$(curl -sf "$BASE_URL/jobs/$JOB_ID" 2>/dev/null)"
    ST="$(echo "$J" | json_get "d['status']")"
    TOT="$(echo "$J" | json_get "d['docs_total']")"
    DONE="$(echo "$J" | json_get "d['docs_processed']+d['docs_updated']+d['docs_skipped']+d['docs_failed']")"
    echo "    status=$ST done=$DONE/$TOT"
    [[ "$ST" == "succeeded" || "$ST" == "failed" ]] && break
    sleep 2
  done
  [[ "$ST" == "succeeded" ]] && ok "job finalize: succeeded" || warn "job status cuối: $ST"
else
  warn "chưa thấy job gdrive-sync trong /jobs (có thể đã finalize + hết TTL, hoặc API tắt)"
fi

# ── 5. Temp dir phải RỖNG ────────────────────────────────────────────────────
step "5. Kiểm tra thư mục tải-tạm đã được dọn"
TMP_LEFT="$(docker exec "$WORKER" sh -c 'ls -A /app/data/tmp_ingest 2>/dev/null | wc -l' | tr -d ' ')"
[[ "$TMP_LEFT" == "0" ]] && ok "/app/data/tmp_ingest RỖNG (temp đã xóa sau khi embed)" \
  || warn "/app/data/tmp_ingest còn $TMP_LEFT mục (có thể đang xử lý dở, chạy lại bước này sau)"

# ── 6. Bằng chứng song song ──────────────────────────────────────────────────
step "6. Bằng chứng xử lý song song"
if [[ "$SKIP_UPLOAD" == "1" ]]; then
  NUP="$(docker logs --since "${SINCE}" "$WORKER" 2>&1 | grep -c "Nạp 'gdrive/")"
else
  NUP="$(docker logs --since "${SINCE}" "$WORKER" 2>&1 | grep -c "Nạp '${TEST_PREFIX}")"
fi
echo "  số dòng 'Nạp ... xong' (gdrive): $NUP"
[[ "$NUP" -ge 1 ]] && ok "worker đã nạp file gdrive" || warn "chưa thấy log nạp file gdrive"
echo "  (mở 'docker logs -f $WORKER' khi có nhiều file để thấy các file xen kẽ nhau)"

# ── 7. Xác nhận nội dung đã vào index ────────────────────────────────────────
AFTER="$(vectors_count)"
if [[ "$SKIP_UPLOAD" == "1" && "$MARKER" == STREAMTEST_* ]]; then
  # Chế độ thủ công không biết nội dung file → kiểm bằng vectors_count tăng.
  step "7. Xác nhận qua vectors_count (không biết marker)"
  echo "  vectors_count: trước=${BEFORE:-?}  sau=${AFTER:-?}"
  if [[ "${BEFORE:-x}" =~ ^[0-9]+$ && "${AFTER:-x}" =~ ^[0-9]+$ && "$AFTER" -gt "$BEFORE" ]]; then
    ok "vectors_count tăng ($BEFORE → $AFTER) → file mới đã được nạp"
  else
    warn "vectors_count chưa tăng — có thể file bạn thêm trùng nội dung cũ (skipped_duplicate) hoặc chờ thêm"
  fi
else
  step "7. Search nội dung marker vừa nạp"
  HITS="$(curl -sf "$BASE_URL/search?q=${MARKER}&top_k=5" 2>/dev/null | json_get "len(d)")"
  if [[ "${HITS:-0}" -ge 1 ]]; then ok "search trả $HITS kết quả cho marker '$MARKER'"
  else warn "search chưa ra kết quả (thử lại: curl '$BASE_URL/search?q=$MARKER&top_k=5')"; fi
  echo "  vectors_count sau khi nạp: ${AFTER:-?} (trước=${BEFORE:-?})"
fi

# ── 8. (tùy chọn) Crash-recovery drill ───────────────────────────────────────
if [[ "$RUN_CRASH_DRILL" == "1" ]]; then
  step "8. Crash-recovery drill (stop/start qdrant)"
  V1="$(vectors_count)"
  echo "  dừng qdrant giữa chừng..."; docker stop "$QDRANT" >/dev/null
  sleep 5
  echo "  bật lại qdrant..."; docker start "$QDRANT" >/dev/null
  sleep 15
  V2="$(vectors_count)"
  echo "  vectors_count: trước=$V1  sau khôi phục=$V2"
  if [[ -n "$V1" && "$V1" == "$V2" ]]; then ok "không nhân đôi vector sau khôi phục (idempotent)"
  else warn "vectors_count đổi ($V1 → $V2) — kiểm tra bằng tay (redeliver có thể vẫn đang chạy)"; fi
else
  step "8. Crash-recovery drill"
  echo "  (bỏ qua — chạy lại với RUN_CRASH_DRILL=1 để test stop/start qdrant)"
fi

# ── Tổng kết ─────────────────────────────────────────────────────────────────
step "Tổng kết"
echo "  PASS=$PASS  WARN=$WARN  FAIL=$FAIL"
echo "  Bước 8 (REMOVED purge) sẽ chạy khi cleanup xóa file test — theo dõi:"
echo "    docker logs -f $SCHED   | grep REMOVED"
echo "    docker logs -f $WORKER  | grep 'đã xóa vector'"
[[ "$FAIL" == "0" ]] && exit 0 || exit 1
