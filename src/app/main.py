import asyncio
import logging
import os
from contextlib import asynccontextmanager

import redis.asyncio as redis_async
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.router import api_router
from app.core.config import settings
from app.core.http_client import HttpClientManager
from app.core.logging import setup_logging
from app.middleware.metrics_middleware import MetricsMiddleware
from app.middleware.request_id import RequestIdMiddleware

setup_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Vòng dò sức khỏe hạ tầng DUY NHẤT phía server (edge-triggered → WebSocket).
    # Chạy trong tiến trình api vì đây là nơi phục vụ dashboard + giữ WS.
    from app.services.health_monitor import run_health_monitor

    health_task = asyncio.create_task(run_health_monitor())
    yield
    health_task.cancel()
    try:
        await health_task
    except (asyncio.CancelledError, Exception):  # noqa: BLE001
        pass
    await HttpClientManager.close()
    try:
        from app.clients.kafka_client import kafka_producer

        await kafka_producer.stop()
    except Exception:  # noqa: BLE001
        pass


app = FastAPI(title="Document Ingestion Pipeline", version="0.1.0", lifespan=lifespan)
app.add_middleware(RequestIdMiddleware)
app.add_middleware(MetricsMiddleware)
# Chỉ bật khi có CORS_ORIGINS trong .env — mặc định KHÔNG whitelist origin nào
# (an toàn theo mặc định, giống các secret/token khác trong Settings).
if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
app.include_router(api_router)


@app.websocket("/ws/pipeline-status")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    redis_url = os.environ.get(
        "CELERY_BROKER_URL", os.environ.get("REDIS_URL", settings.redis_url)
    )
    pubsub = None
    client = None
    try:
        client = redis_async.from_url(redis_url)
        pubsub = client.pubsub()
        await pubsub.subscribe("pipeline_updates")

        while True:
            message = await pubsub.get_message(
                ignore_subscribe_messages=True, timeout=1.0
            )
            if message and message.get("data"):
                await websocket.send_text(message["data"].decode("utf-8"))
            await asyncio.sleep(0.1)
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        logger.error(f"WebSocket error: {e}")
    finally:
        try:
            if pubsub:
                await pubsub.unsubscribe("pipeline_updates")
            if client:
                await client.aclose()
        except Exception:  # noqa: BLE001
            pass


# /app/static (thư mục CHA của package app/), KHÔNG phải /app/app/static — vì
# docker-compose bind-mount ./src/app:/app/app sẽ che mất mọi thứ nằm trong đó.
# Vẫn bọc os.path.exists() bên dưới nên chạy uvicorn ngoài Docker không lỗi.
static_dir = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static"
)
if os.path.exists(static_dir):
    next_static_dir = os.path.join(static_dir, "_next")
    if os.path.exists(next_static_dir):
        app.mount("/_next", StaticFiles(directory=next_static_dir), name="next_static")

    public_dir = os.path.join(static_dir, "public")
    if os.path.exists(public_dir):
        app.mount("/public", StaticFiles(directory=public_dir), name="public")

    @app.exception_handler(404)
    async def custom_404_handler(request: Request, exc):
        path = request.url.path.lstrip("/")
        if (
            request.method == "GET"
            and not path.startswith("api/")
            and not path.startswith("v1/")
            and not path.startswith("_")
            and path not in ["health", "ready", "metrics", "openapi.json", "docs"]
        ):
            file_path = os.path.join(static_dir, path)
            if os.path.isfile(file_path):
                return FileResponse(file_path)

            html_file_path = os.path.join(static_dir, f"{path}.html")
            if os.path.isfile(html_file_path):
                return FileResponse(html_file_path)

            return FileResponse(os.path.join(static_dir, "index.html"))

        return JSONResponse(
            status_code=404,
            content={"detail": getattr(exc, "detail", "Not Found")},
        )
