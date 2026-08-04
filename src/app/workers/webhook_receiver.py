"""
Webhook Receiver (ASGI app tối giản, ĐỨNG RIÊNG khỏi ``api`` đầy đủ)
====================================================================
Chỉ mount ĐÚNG 1 route (``POST /webhooks/gdrive``). Lý do tách riêng thay vì
dùng chung app ``api`` (vốn có `/rag/chat`, `/ingest/run`, `/search`...):

  Cloudflare Tunnel forward TOÀN BỘ path tới container đích — nếu trỏ vào
  ``api:8000`` thì MỌI route (không có xác thực) sẽ bị lộ ra Internet công khai,
  không chỉ riêng webhook. App này giới hạn bề mặt lộ ra đúng 1 endpoint (đã có
  xác thực token), và tắt hẳn ``/docs``/``/openapi.json`` để không quảng cáo API
  ra ngoài.

Chạy độc lập:
  ``python -m uvicorn app.workers.webhook_receiver:app --port 8080``
"""

from __future__ import annotations

import logging

from fastapi import FastAPI

from app.api.routes.webhooks import router as webhooks_router

# Uvicorn KHÔNG cấu hình logger của app → không có basicConfig thì Python dùng
# "last resort handler" (chỉ in WARNING trở lên) và NUỐT hết log INFO — mất luôn
# dòng "nhận notification" quan trọng nhất khi theo dõi real-time.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

app = FastAPI(
    title="GDrive Webhook Receiver",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.include_router(webhooks_router)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Healthcheck nội bộ (không phải route nghiệp vụ, an toàn để lộ)."""
    return {"status": "ok"}
