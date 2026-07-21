from fastapi import APIRouter

from app.api.routes.chat import router as chat_router
from app.api.routes.health import router as health_router
from app.api.routes.ingest import router as ingest_router
from app.api.routes.jobs import router as jobs_router
from app.api.routes.rag import router as rag_router
from app.api.routes.search import router as search_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(ingest_router)
api_router.include_router(jobs_router)
api_router.include_router(search_router)
api_router.include_router(rag_router, prefix="/rag", tags=["RAG"])
api_router.include_router(chat_router)
