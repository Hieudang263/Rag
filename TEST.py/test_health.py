#!/usr/bin/env python3
"""
test_health.py
Kiểm tra nhanh /health và /ready

Yêu cầu: pip install requests
Chạy:    python3 test_health.py
"""

import os
import sys

import requests

BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000")


def check_endpoint(path: str):
    print(f"Testing {path} endpoint...")
    try:
        resp = requests.get(f"{BASE_URL}{path}", timeout=10)
        resp.raise_for_status()
    except requests.exceptions.RequestException:
        print(f"{path} check failed")
        sys.exit(1)
    print(f"\n{path} check passed!")


def main():
    check_endpoint("/health")
    check_endpoint("/ready")


if __name__ == "__main__":
    main()
