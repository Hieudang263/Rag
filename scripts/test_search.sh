#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# test_search.sh — Tìm kiếm ngữ nghĩa với giao diện terminal đẹp
#
# Cách dùng:
#   bash scripts/test_search.sh "quy định đi trễ"
#   bash scripts/test_search.sh "công ty làm về lĩnh vực gì" 5
#
# Tham số:
#   $1  Câu hỏi / từ khóa tìm kiếm (bắt buộc)
#   $2  Số kết quả trả về - top_k (tùy chọn, mặc định = 5)
# ─────────────────────────────────────────────────────────────────
set -euo pipefail

API_URL="http://localhost:8000"

QUERY="${1:-}"
TOP_K="${2:-5}"

if [ -z "$QUERY" ]; then
    echo "Cách dùng: bash scripts/test_search.sh \"câu hỏi của bạn\" [top_k]"
    echo "Ví dụ:     bash scripts/test_search.sh \"quy định đi trễ\" 3"
    exit 1
fi

# Gọi API, lưu vào biến
RAW=$(curl -s -G "$API_URL/search" \
    --data-urlencode "q=$QUERY" \
    --data-urlencode "top_k=$TOP_K")

# Truyền JSON qua biến môi trường để Python đọc
SEARCH_RAW="$RAW" SEARCH_QUERY="$QUERY" SEARCH_TOP_K="$TOP_K" python3 - <<'PYEOF'
import sys
import json
import os
import unicodedata
import textwrap

# ANSI colors
RESET   = "\033[0m"
BOLD    = "\033[1m"
DIM     = "\033[2m"
GREEN   = "\033[32m"
YELLOW  = "\033[33m"
CYAN    = "\033[36m"
MAGENTA = "\033[35m"
RED     = "\033[31m"
WHITE   = "\033[97m"

query  = os.environ["SEARCH_QUERY"]
top_k  = os.environ["SEARCH_TOP_K"]
raw    = os.environ["SEARCH_RAW"].strip()

def normalize(text: str) -> str:
    """NFC normalize, gộp dòng trắng thừa."""
    text = unicodedata.normalize("NFC", text)
    lines = [line.strip() for line in text.splitlines()]
    lines = [l for l in lines if l]
    return " ".join(lines)   # thành 1 đoạn để wrap đẹp

def score_bar(score: float, width: int = 20) -> str:
    filled = int(score * width)
    bar    = "█" * filled + "░" * (width - filled)
    color  = GREEN if score >= 0.6 else YELLOW if score >= 0.35 else RED
    return f"{color}{bar}{RESET}"

def score_label(score: float) -> str:
    pct = score * 100
    if pct >= 70:   return f"{GREEN}Rất liên quan{RESET}"
    if pct >= 45:   return f"{YELLOW}Liên quan{RESET}"
    if pct >= 25:   return f"{CYAN}Có thể liên quan{RESET}"
    return f"{RED}Ít liên quan{RESET}"

# Parse
try:
    results = json.loads(raw)
except json.JSONDecodeError:
    print(f"{RED}❌ API trả về dữ liệu không hợp lệ:{RESET}")
    print(raw[:500])
    sys.exit(1)

try:
    W = os.get_terminal_size().columns
except OSError:
    W = 80
W = min(W, 72)
div = "─" * W

# ── Header ────────────────────────────────────────────────────
print()
print(f"{CYAN}{BOLD}{'═' * W}{RESET}")
print(f"{CYAN}{BOLD}  🔍  KẾT QUẢ TÌM KIẾM NGỮ NGHĨA{RESET}")
print(f"{CYAN}{BOLD}{'═' * W}{RESET}")
print(f"  {DIM}Câu hỏi :{RESET} {BOLD}{WHITE}{query}{RESET}")
print(f"  {DIM}Top-K   :{RESET} {top_k}  |  {DIM}Endpoint :{RESET} GET /search")
print(f"{CYAN}{'═' * W}{RESET}")

# ── Rỗng ──────────────────────────────────────────────────────
if not results:
    print()
    print(f"  {YELLOW}⚠  Không tìm thấy kết quả nào.{RESET}")
    print(f"  {DIM}Gợi ý: Hãy ingest tài liệu trước rồi tìm kiếm lại.{RESET}")
    print(f"  {DIM}       bash scripts/test_e2e_async.sh{RESET}")
    print()
    sys.exit(0)

# ── Từng kết quả ──────────────────────────────────────────────
for idx, item in enumerate(results, 1):
    source    = item.get("source_file", "unknown")
    score     = float(item.get("score", 0))
    excerpt   = normalize(item.get("excerpt", ""))
    meta      = item.get("metadata", {})
    chunk_idx = meta.get("chunk_index", "?")
    version   = meta.get("version", 1)
    char_s    = meta.get("char_start", "?")
    char_e    = meta.get("char_end", "?")

    print()
    # Tiêu đề
    rank_color = [MAGENTA, CYAN, YELLOW, WHITE, DIM][min(idx - 1, 4)]
    print(f"  {rank_color}{BOLD}#{idx}{RESET}  "
          f"{BOLD}{WHITE}{source}{RESET}  "
          f"{DIM}(chunk #{chunk_idx}, phiên bản v{version}){RESET}")
    print(f"  {DIM}{div}{RESET}")

    # Score bar
    bar   = score_bar(score)
    label = score_label(score)
    print(f"  {DIM}Độ liên quan:{RESET}  {bar}  {BOLD}{score*100:.1f}%{RESET}  {label}")

    # Vị trí trong file
    print(f"  {DIM}Vị trí file :{RESET}  {DIM}ký tự {char_s} – {char_e}{RESET}")

    # Trích dẫn
    print(f"  {DIM}Trích dẫn   :{RESET}")
    wrapped = textwrap.fill(
        excerpt,
        width=W - 6,
        initial_indent="     ",
        subsequent_indent="     ",
        break_long_words=False,
        break_on_hyphens=False,
    )
    print(f"{CYAN}{wrapped}{RESET}")

# ── Footer ────────────────────────────────────────────────────
print()
print(f"{DIM}{div}{RESET}")
print(f"  {DIM}Tổng {len(results)} kết quả  ·  Sắp xếp theo độ liên quan giảm dần{RESET}")
print(f"{DIM}{div}{RESET}")
print()
PYEOF
