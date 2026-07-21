import logging

from fastapi import HTTPException

from app.schemas.rag import RagAskRequest, RagAskResponse
from app.services.rag_service import RagService

logger = logging.getLogger(__name__)


class RagController:
    def __init__(self):
        self.rag_service = RagService()

    async def ask(self, request: RagAskRequest) -> RagAskResponse:
        """
        Nhận request, điều hướng qua service và chuẩn bị response.
        """
        try:
            (
                answer,
                sources,
                latency_ms,
                model,
                token_usage,
                confidence,
                top_score,
                _sub_queries,
            ) = await self.rag_service.ask(request.question)

            return RagAskResponse(
                answer=answer,
                sources=sources,
                latency_ms=latency_ms,
                model=model,
                token_usage=token_usage,
                confidence=confidence,
                top_score=top_score,
            )
        except Exception as e:
            logger.error(f"Error in RagController.ask: {e}", exc_info=True)
            # Ném HTTPException để FastAPI trả về lỗi 500
            raise HTTPException(
                status_code=500, detail="Internal server error during RAG processing."
            ) from e
