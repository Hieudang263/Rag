#!/usr/bin/env python3
"""
Stress Test Executor
====================
Target: http://localhost:8000/rag/chat and /rag/ask
Concurrently simulates users sending queries, calculates performance metrics,
and prints a summary report (Mean, p95, Max latencies).
"""

import math
import random
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import httpx

# Configuration defaults
BASE_URL = "http://localhost:8000"
CONCURRENT_USERS = 5
REQUESTS_PER_USER = 6
TIMEOUT_SECONDS = 15.0

QUESTIONS = [
    # Short queries (< 15 words)
    "Quy trình xử lý hồ sơ nhân sự?",
    "Địa chỉ văn phòng công ty ở đâu?",
    "Hồ sơ cần nộp gồm những gì?",
    # Complex queries (>= 15 words) that trigger Multi-Query Expansion
    "Làm thế nào để đăng ký nghỉ phép năm và các thủ tục liên quan đến nghỉ thai sản của công ty?",
    "Quy chế lương thưởng và phúc lợi cho nhân viên chính thức trong năm 2026 được tính như thế nào?",
]


def calculate_percentile(latencies, q):
    """Calculate the q-th percentile of a list of latencies using linear interpolation."""
    if not latencies:
        return 0.0
    sorted_latencies = sorted(latencies)
    k = (len(sorted_latencies) - 1) * q
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_latencies[int(k)]
    d0 = sorted_latencies[int(f)] * (c - k)
    d1 = sorted_latencies[int(c)] * (k - f)
    return d0 + d1


def simulate_user(user_id):
    """Simulate a single user session sending requests to /rag/chat and /rag/ask."""
    session_id = f"stress-session-{uuid.uuid4().hex[:8]}"
    client = httpx.Client(timeout=TIMEOUT_SECONDS)
    results = []

    for i in range(REQUESTS_PER_USER):
        # Alternate between /rag/chat (with history) and /rag/ask (without history)
        endpoint = "/rag/chat" if i % 2 == 0 else "/rag/ask"
        question = random.choice(QUESTIONS)

        payload = {"question": question}
        if endpoint == "/rag/chat":
            payload["session_id"] = session_id

        url = f"{BASE_URL}{endpoint}"
        start_time = time.perf_counter()
        success = False
        error_msg = ""
        status_code = None

        try:
            resp = client.post(url, json=payload)
            latency = (time.perf_counter() - start_time) * 1000.0  # in ms
            status_code = resp.status_code
            if resp.status_code == 200:
                # Check for system error message returned inside 200 OK
                resp_json = resp.json()
                if "Hệ thống AI đang xử lý" in resp_json.get("answer", ""):
                    error_msg = "LLM Internal Error"
                else:
                    success = True
            else:
                error_msg = f"HTTP {resp.status_code}"
        except Exception as e:
            latency = (time.perf_counter() - start_time) * 1000.0
            error_msg = type(e).__name__

        results.append(
            {
                "endpoint": endpoint,
                "latency": latency,
                "success": success,
                "error": error_msg,
                "status_code": status_code,
            }
        )

        # Small think time between requests (0.1 - 0.5s)
        time.sleep(random.uniform(0.1, 0.5))

    client.close()
    return results


def main():
    print("====================================================")
    print("           RAG SERVICE STRESS TEST RUNNER           ")
    print("====================================================")
    print(f"Target Base URL:     {BASE_URL}")
    print(f"Concurrent Users:    {CONCURRENT_USERS}")
    print(f"Requests per User:   {REQUESTS_PER_USER}")
    print(f"Total Requests:      {CONCURRENT_USERS * REQUESTS_PER_USER}")
    print("----------------------------------------------------")
    print("Starting stress test...")

    all_results = []
    start_test_time = time.perf_counter()

    with ThreadPoolExecutor(max_workers=CONCURRENT_USERS) as executor:
        futures = [executor.submit(simulate_user, i) for i in range(CONCURRENT_USERS)]
        for future in as_completed(futures):
            try:
                user_res = future.result()
                all_results.extend(user_res)
            except Exception as e:
                print(f"Worker thread error: {e}", file=sys.stderr)

    total_duration = time.perf_counter() - start_test_time

    # Calculate metrics
    total_reqs = len(all_results)
    successful_reqs = sum(1 for r in all_results if r["success"])
    failed_reqs = total_reqs - successful_reqs

    latencies = [r["latency"] for r in all_results]
    chat_latencies = [r["latency"] for r in all_results if r["endpoint"] == "/rag/chat"]
    ask_latencies = [r["latency"] for r in all_results if r["endpoint"] == "/rag/ask"]

    def compute_stats(data):
        if not data:
            return 0.0, 0.0, 0.0
        mean = sum(data) / len(data)
        p95 = calculate_percentile(data, 0.95)
        max_val = max(data)
        return mean, p95, max_val

    overall_mean, overall_p95, overall_max = compute_stats(latencies)
    chat_mean, chat_p95, chat_max = compute_stats(chat_latencies)
    ask_mean, ask_p95, ask_max = compute_stats(ask_latencies)

    # Count errors by type
    error_counts = {}
    for r in all_results:
        if not r["success"]:
            err = r["error"] or f"Status {r['status_code']}"
            error_counts[err] = error_counts.get(err, 0) + 1

    print("\n=================== TEST RESULTS ===================")
    print(f"Total Test Duration:  {total_duration:.2f} seconds")
    print(f"Total Requests:       {total_reqs}")
    print(f"Successful Requests:  {successful_reqs}")
    print(f"Failed Requests:      {failed_reqs}")
    if total_duration > 0:
        print(f"Throughput:           {total_reqs / total_duration:.2f} req/sec")

    print("\n---------------- Latency Metrics -------------------")
    print(
        f"Overall Latency:      Mean = {overall_mean:.2f} ms | P95 = {overall_p95:.2f} ms | Max = {overall_max:.2f} ms"
    )
    print(
        f"/rag/chat Latency:    Mean = {chat_mean:.2f} ms | P95 = {chat_p95:.2f} ms | Max = {chat_max:.2f} ms"
    )
    print(
        f"/rag/ask Latency:     Mean = {ask_mean:.2f} ms | P95 = {ask_p95:.2f} ms | Max = {ask_max:.2f} ms"
    )

    if error_counts:
        print("\n---------------- Error Breakdown -------------------")
        for err, count in error_counts.items():
            print(f" - {err}: {count} occurrences")

        # Check if they are connection/server errors
        has_connection_error = any(
            "Connect" in err or "http" in err.lower() for err in error_counts
        )
        if has_connection_error:
            print(
                "\n[NOTE] Some requests failed to connect. Make sure the FastAPI application is running locally."
            )

    print("====================================================")


if __name__ == "__main__":
    main()
