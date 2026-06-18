from fastapi import FastAPI

from app.api.router import api_router
from app.middleware.request_id import RequestIdMiddleware

app = FastAPI(title="Document Ingestion Pipeline", version="0.1.0")
app.add_middleware(RequestIdMiddleware)
app.include_router(api_router)
