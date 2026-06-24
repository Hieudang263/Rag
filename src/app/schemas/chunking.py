"""
Pydantic schemas cho Chunking API.
"""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field, model_validator


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------


class ChunkRequest(BaseModel):
    """Body của POST /ingest/chunk."""

    text: str = Field(
        ...,
        min_length=1,
        description="Nội dung văn bản cần chia nhỏ.",
        examples=["Đây là một đoạn văn bản mẫu để thử nghiệm chunking."],
    )
    source: Optional[str] = Field(
        default="",
        description="Tên tài liệu hoặc đường dẫn gốc (tuỳ chọn, dùng cho metadata).",
        examples=["document.txt"],
    )
    chunk_size: Optional[int] = Field(
        default=None,
        gt=0,
        description=(
            "Kích thước chunk tối đa (số ký tự). "
            "Nếu không truyền, sẽ dùng giá trị CHUNK_SIZE từ biến môi trường."
        ),
        examples=[500],
    )
    chunk_overlap: Optional[int] = Field(
        default=None,
        ge=0,
        description=(
            "Số ký tự trùng lặp giữa 2 chunk liền kề. "
            "Nếu không truyền, sẽ dùng giá trị CHUNK_OVERLAP từ biến môi trường."
        ),
        examples=[50],
    )

    @model_validator(mode="after")
    def validate_overlap_lt_size(self) -> "ChunkRequest":
        size = self.chunk_size
        overlap = self.chunk_overlap
        # Chỉ validate nếu cả hai đều được cung cấp trong request
        if size is not None and overlap is not None:
            if overlap >= size:
                raise ValueError(
                    f"chunk_overlap ({overlap}) phải nhỏ hơn chunk_size ({size})."
                )
        return self


# ---------------------------------------------------------------------------
# Response
# ---------------------------------------------------------------------------


class ChunkItem(BaseModel):
    """Một chunk trong kết quả."""

    index: int = Field(..., description="Số thứ tự chunk (bắt đầu từ 0).")
    text: str = Field(..., description="Nội dung text của chunk.")
    size: int = Field(..., description="Số ký tự của chunk.")
    char_start: int = Field(..., description="Vị trí ký tự bắt đầu trong văn bản gốc.")
    char_end: int = Field(..., description="Vị trí ký tự kết thúc trong văn bản gốc.")


class ChunkResponse(BaseModel):
    """Response của POST /ingest/chunk."""

    source: str = Field(..., description="Tên tài liệu gốc.")
    chunk_size: int = Field(..., description="Kích thước chunk đã dùng.")
    chunk_overlap: int = Field(..., description="Overlap đã dùng.")
    total_chunks: int = Field(..., description="Tổng số chunk tạo ra.")
    chunks: List[ChunkItem] = Field(..., description="Danh sách các chunk.")
