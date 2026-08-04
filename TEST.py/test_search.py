#!/usr/bin/env python3
"""
test_search.py — Tìm kiếm ngữ nghĩa với giao diện terminal đẹp

Cách dùng:
    python3 test_search.py "quy định đi trễ"
    python3 test_search.py "công ty làm về lĩnh vực gì" 5

Tham số:
    argv[1]  Câu hỏi / từ khóa tìm kiếm (bắt buộc)
    argv[2]  Số kết quả trả về - top_k (tùy chọn, mặc định = 5)

Yêu cầu: pip install requests
"""

import json
import os
import sys
import textwrap
import unicodedata

import requests

API_URL = os.environ.get("API_URL", "http://localhost:8000")

# ANSI colors
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
CYAN = "\033[36m"
MAGENTA = "\033[35m"
RED = "\033[31m"
WHITE = "\033[97m"


def normalize(text: str) -> str:
    """NFC normalize, gộp dòng trắng thừa."""
    text = unicodedata.normalize("NFC", text)
    lines = [line.strip() for line in text.splitlines()]
    lines = [l for l in lines if l]
    return " ".join(lines)  # thành 1 đoạn để wrap đẹp


def score_bar(score: float, width: int = 20) -> str:
    filled = int(score * width)
    bar = "█" * filled + "░" * (width - filled)
    color = GREEN if score >= 0.6 else YELLOW if score >= 0.35 else RED
    return f"{color}{bar}{RESET}"


def score_label(score: float) -> str:
    pct = score * 100
    if pct >= 70:
        return f"{GREEN}Rất liên quan{RESET}"
    if pct >= 45:
        return f"{YELLOW}Liên quan{RESET}"
    if pct >= 25:
        return f"{CYAN}Có thể liên quan{RESET}"
    return f"{RED}Ít liên quan{RESET}"


def main():
    if len(sys.argv) < 2 or not sys.argv[1]:
        print('Cách dùng: python3 test_search.py "câu hỏi của bạn" [top_k]')
        print('Ví dụ:     python3 test_search.py "quy định đi trễ" 3')
        sys.exit(1)

    query = sys.argv[1]
    top_k = sys.argv[2] if len(sys.argv) > 2 else "5"

    try:
        resp = requests.get(
            f"{API_URL}/search",
            params={"q": query, "top_k": top_k},
            timeout=30,
        )
        raw = resp.text.strip()
    except requests.exceptions.RequestException as e:
        print(f"{RED}❌ Không gọi được API: {e}{RESET}")
        sys.exit(1)

    try:
        results = json.loads(raw)
    except json.JSONDecodeError:
        print(f"{RED}❌ API trả về dữ liệu không hợp lệ:{RESET}")
        print(raw[:500])
        sys.exit(1)

    try:
        w = os.get_terminal_size().columns
    except OSError:
        w = 80
    w = min(w, 72)
    div = "─" * w

    # ── Header ────────────────────────────────────────────────
    print()
    print(f"{CYAN}{BOLD}{'═' * w}{RESET}")
    print(f"{CYAN}{BOLD}  🔍  KẾT QUẢ TÌM KIẾM NGỮ NGHĨA{RESET}")
    print(f"{CYAN}{BOLD}{'═' * w}{RESET}")
    print(f"  {DIM}Câu hỏi :{RESET} {BOLD}{WHITE}{query}{RESET}")
    print(f"  {DIM}Top-K   :{RESET} {top_k}  |  {DIM}Endpoint :{RESET} GET /search")
    print(f"{CYAN}{'═' * w}{RESET}")

    # ── Rỗng ──────────────────────────────────────────────────
    if not results:
        print()
        print(f"  {YELLOW}⚠  Không tìm thấy kết quả nào.{RESET}")
        print(f"  {DIM}Gợi ý: Hãy ingest tài liệu trước rồi tìm kiếm lại.{RESET}")
        print(f"  {DIM}       python3 test_e2e_async.py{RESET}")
        print()
        sys.exit(0)

    # ── Từng kết quả ──────────────────────────────────────────
    for idx, item in enumerate(results, 1):
        source = item.get("source_file", "unknown")
        score = float(item.get("score", 0))
        excerpt = normalize(item.get("excerpt", ""))
        meta = item.get("metadata", {})
        chunk_idx = meta.get("chunk_index", "?")
        version = meta.get("version", 1)
        char_s = meta.get("char_start", "?")
        char_e = meta.get("char_end", "?")

        print()
        rank_color = [MAGENTA, CYAN, YELLOW, WHITE, DIM][min(idx - 1, 4)]
        print(
            f"  {rank_color}{BOLD}#{idx}{RESET}  "
            f"{BOLD}{WHITE}{source}{RESET}  "
            f"{DIM}(chunk #{chunk_idx}, phiên bản v{version}){RESET}"
        )
        print(f"  {DIM}{div}{RESET}")

        bar = score_bar(score)
        label = score_label(score)
        print(f"  {DIM}Độ liên quan:{RESET}  {bar}  {BOLD}{score * 100:.1f}%{RESET}  {label}")

        print(f"  {DIM}Vị trí file :{RESET}  {DIM}ký tự {char_s} – {char_e}{RESET}")

        print(f"  {DIM}Trích dẫn   :{RESET}")
        wrapped = textwrap.fill(
            excerpt,
            width=w - 6,
            initial_indent="     ",
            subsequent_indent="     ",
            break_long_words=False,
            break_on_hyphens=False,
        )
        print(f"{CYAN}{wrapped}{RESET}")

    # ── Footer ────────────────────────────────────────────────
    print()
    print(f"{DIM}{div}{RESET}")
    print(f"  {DIM}Tổng {len(results)} kết quả  ·  Sắp xếp theo độ liên quan giảm dần{RESET}")
    print(f"{DIM}{div}{RESET}")
    print()


if __name__ == "__main__":
    main()
