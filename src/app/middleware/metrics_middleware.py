from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.core.metrics_state import metrics_state


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        metrics_state.record_request(is_error=response.status_code >= 400)
        return response