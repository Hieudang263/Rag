from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.router import api_router
from app.core.http_client import HttpClientManager
from app.core.logging import setup_logging
from app.middleware.metrics_middleware import MetricsMiddleware
from app.middleware.request_id import RequestIdMiddleware

setup_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Khởi tạo các resource khi start app (nếu cần)
    yield
    # Đóng httpx client + Kafka producer an toàn khi shutdown app
    await HttpClientManager.close()
    try:
        from app.clients.kafka_client import kafka_producer

        await kafka_producer.stop()
    except Exception:  # noqa: BLE001 - shutdown best-effort
        pass


app = FastAPI(title="Document Ingestion Pipeline", version="0.1.0", lifespan=lifespan)
app.add_middleware(RequestIdMiddleware)
app.add_middleware(MetricsMiddleware)
app.include_router(api_router)