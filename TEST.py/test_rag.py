#!/usr/bin/env python3
"""
test_rag.py
Gửi 1 câu hỏi tới POST /rag/chat và in kết quả.

Yêu cầu: pip install requests
Chạy:    python3 test_rag.py

Lưu ý: file .sh gốc có 3 dòng gán QUESTION= liên tiếp (bash chỉ giữ dòng cuối).
Giữ lại giá trị cuối cùng đó ở đây; đổi biến QUESTION bên dưới nếu muốn hỏi câu khác.
"""

import json
import os
import sys

import requests

BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000")

QUESTION = os.environ.get("QUESTION", "Hieudang có đẹp trai không")


def main():
    print(f"Asking question: {QUESTION}")
    try:
        resp = requests.post(
            f"{BASE_URL}/rag/chat",
            headers={"Content-Type": "application/json"},
            json={"session_id": "test-session-123", "question": QUESTION},
            timeout=60,
        )
        resp.raise_for_status()
    except requests.exceptions.RequestException:
        print("RAG request failed")
        sys.exit(1)

    try:
        print(json.dumps(resp.json(), indent=4, ensure_ascii=False))
    except (ValueError, json.JSONDecodeError):
        print(resp.text)

    print("\nQuery completed successfully!")


if __name__ == "__main__":
    main()
