from fastapi import APIRouter, Depends

from app.controllers.rag_controller import RagController
from app.schemas.rag import RagAskRequest, RagAskResponse

router = APIRouter()


# Dùng Dependency Injection để inject controller.
# Ở đây dùng cách đơn giản là khởi tạo hoặc trả về instance.
def get_rag_controller() -> RagController:
    return RagController()


@router.post("/ask", response_model=RagAskResponse, summary="Ask a question using RAG")
async def ask_question(
    request: RagAskRequest,
    controller: RagController = Depends(get_rag_controller),  # noqa: B008
) -> RagAskResponse:
    """
    Endpoint RAG Ask:
    Nhận câu hỏi của người dùng, tìm kiếm ngữ cảnh từ Vector DB
    và dùng LLM sinh câu trả lời.
    """
    return await controller.ask(request)
