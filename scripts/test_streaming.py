import json

import httpx


def test_stream():
    url = "http://localhost:8000/rag/stream"
    payload = {
        "session_id": "test-stream-123",
        "question": "Chào bạn, hãy giới thiệu sơ lược về bản thân.",
    }

    print(">>> Bắt đầu gửi request tới /rag/stream...")
    with httpx.stream("POST", url, json=payload, timeout=60.0) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if line.startswith("data: "):
                data_str = line[6:]
                try:
                    data = json.loads(data_str)
                    content = data.get("content", "")
                    # In thẳng ra màn hình không xuống dòng (flush ngay lập tức)
                    print(content, end="", flush=True)
                    if data.get("is_final"):
                        print("\n\n[ĐÃ HOÀN TẤT LUỒNG STREAM]")
                except json.JSONDecodeError:
                    print(f"\n[LỖI PARSE JSON]: {data_str}")


if __name__ == "__main__":
    test_stream()
