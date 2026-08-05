from fastapi import APIRouter

from app.api.routes.chat import router as chat_router
from app.api.routes.config import router as config_router
from app.api.routes.eval import router as eval_router
from app.api.routes.health import router as health_router
from app.api.routes.ingest import router as ingest_router
from app.api.routes.jobs import router as jobs_router
from app.api.routes.metrics import router as metrics_router
from app.api.routes.openai_compat import router as openai_compat_router
from app.api.routes.search import router as search_router
from app.api.routes.webhooks import router as webhooks_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(config_router)
api_router.include_router(ingest_router)
api_router.include_router(jobs_router)
api_router.include_router(metrics_router)
api_router.include_router(search_router)
api_router.include_router(chat_router)
api_router.include_router(eval_router)
api_router.include_router(webhooks_router)
api_router.include_router(openai_compat_router)
