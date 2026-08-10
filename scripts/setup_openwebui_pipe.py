"""
OpenWebUI Custom Pipe: Alex Dang Pro / Alex Dang Flash (RAG Hybrid BM25 + Fusion)
====================================================================
Script mã nguồn Pipe function cho OpenWebUI. Đăng ký Pipe này trong
Admin Settings -> Functions -> Create Function trên OpenWebUI (http://localhost:3000)
để có citation badge THẬT (bấm mở được, đúng top-5 theo điểm) dưới câu trả lời,
và chọn được giữa 2 model:
  - Alex Dang Pro   — bật RAG Fusion (multi-query expansion), chất lượng cao hơn
                      với câu hỏi phức tạp, chậm hơn.
  - Alex Dang Flash — tắt RAG Fusion, luôn retrieve 1 lượt, nhanh hơn.

LÝ DO CẦN PIPE (thay vì "Direct Connection" ở Admin > Connections):
OpenWebUI KHÔNG đọc field "sources"/"citations" tùy chỉnh trong response HTTP thô
của kiểu kết nối OpenAI-compatible thường ("Direct Connection"). Citation thật chỉ
hiện được qua cơ chế Pipe, dùng __event_emitter__({"type": "source", "data": ...})
để phát từng citation — xem docs.openwebui.com/features/extensibility/plugin/development/events.

Pipe này chỉ là 1 lớp mỏng: gọi thẳng POST /v1/chat/completions (đã có sẵn, KHÔNG
đổi gì ở backend) rồi dịch lại đúng field "sources" đã có sẵn trong SSE response
sang __event_emitter__ type="source" mà OpenWebUI thật sự hiểu. Model đã chọn
(Pro/Flash) được forward nguyên vẹn trong "model" — backend tự quyết định có bật
RAG Fusion hay không dựa vào giá trị này.

Sau khi cài đặt:
  1. Đăng nhập OpenWebUI với quyền Admin.
  2. Admin Settings -> Functions -> "+" (Create Function).
  3. Paste PIPE_CODE bên dưới, Save.
  4. Bấm vào icon Valves (bánh răng) của function vừa tạo, điền:
       RAG_API_KEY = giá trị OPENAI_COMPAT_API_KEY trong .env
  5. Bật (enable) function. Ở màn hình Chat, chọn model "Alex Dang Pro" hoặc
     "Alex Dang Flash" (khác model của Direct Connection cũ, nếu còn).
  6. Nên xoá/tắt Direct Connection cũ trong Admin > Connections để tránh model
     trùng tên trong dropdown (bản đó không có citation thật, không tách Pro/Flash).
"""

PIPE_CODE = '''"""
title: Alex Dang RAG (Pro / Flash)
description: Pipe gọi RAG backend, phát citation badge thật qua __event_emitter__, chọn được Pro (RAG Fusion) hoặc Flash (nhanh hơn).
"""

import json

import httpx
from pydantic import BaseModel, Field

PRO_MODEL_ID = "alex-dang-pro"
FLASH_MODEL_ID = "alex-dang-flash"


class Pipe:
    class Valves(BaseModel):
        RAG_API_BASE_URL: str = Field(
            default="http://host.docker.internal:8000/v1",
            description="Base URL của RAG API (khớp OPENAI_API_BASE_URL trong .env).",
        )
        RAG_API_KEY: str = Field(
            default="",
            description="Khớp OPENAI_COMPAT_API_KEY trong .env. Rỗng = mọi request bị từ chối.",
        )

    def __init__(self):
        self.type = "manifold"
        self.id = "alex-dang-rag"
        self.name = "Alex Dang RAG"
        self.valves = self.Valves()

    async def pipes(self):
        return [
            {"id": PRO_MODEL_ID, "name": "Alex Dang Pro"},
            {"id": FLASH_MODEL_ID, "name": "Alex Dang Flash"},
        ]

    async def pipe(self, body: dict, __event_emitter__=None):
        url = f"{self.valves.RAG_API_BASE_URL.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {self.valves.RAG_API_KEY}"}

        # OpenWebUI gắn thêm prefix của function trước dấu "." (vd
        # "alex-dang-rag.alex-dang-flash") — không parse cứng theo vị trí dấu
        # chấm (format prefix có thể đổi), chỉ cần so khớp chuỗi con id mình
        # tự đặt trong pipes() ở trên.
        raw_model = body.get("model", "")
        model_id = FLASH_MODEL_ID if FLASH_MODEL_ID in raw_model else PRO_MODEL_ID
        payload = {**body, "model": model_id, "stream": True}

        try:
            async with httpx.AsyncClient(timeout=120) as client:
                async with client.stream(
                    "POST", url, json=payload, headers=headers
                ) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        raw = line[len("data: ") :].strip()
                        if not raw or raw == "[DONE]":
                            continue

                        chunk = json.loads(raw)

                        # Citation TRƯỚC nội dung (đúng khuyến nghị OpenWebUI) — mỗi
                        # phần tử "sources" đã đúng shape source/document/metadata.
                        sources = chunk.get("sources")
                        if sources and __event_emitter__:
                            for src in sources:
                                await __event_emitter__(
                                    {"type": "source", "data": src}
                                )

                        choices = chunk.get("choices") or []
                        if choices:
                            content = choices[0].get("delta", {}).get("content")
                            if content:
                                yield content
        except Exception as exc:  # noqa: BLE001
            yield f"\\n[Lỗi kết nối RAG backend: {exc}]"
'''

if __name__ == "__main__":
    print("=== Pipe function cho OpenWebUI (Admin > Functions > Create Function) ===")
    print(PIPE_CODE)
