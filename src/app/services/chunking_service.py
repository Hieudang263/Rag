"""
Chunking Service – Task 1.12
============================
Module chia nhỏ văn bản (chunking) với tham số cấu hình động:
    - CHUNK_SIZE   : số ký tự tối đa mỗi chunk
    - CHUNK_OVERLAP: số ký tự trùng lặp giữa 2 chunk liền kề

Chiến lược:
    1. Recursive Character Splitting: ưu tiên tách tại ranh giới đoạn văn
       ("\n\n"), rồi dòng ("\n"), rồi câu (". "), rồi từ (" "), cuối
       cùng mới tách cứng theo ký tự.
    2. Đảm bảo KHÔNG có chunk nào rỗng sau khi trim.
    3. chunk_overlap < chunk_size (validated khi khởi tạo Chunker).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class Chunk:
    """Một đoạn văn bản sau khi chia nhỏ."""

    index: int
    text: str
    char_start: int  # vị trí ký tự bắt đầu trong văn bản gốc (approximate)
    char_end: int    # vị trí ký tự kết thúc trong văn bản gốc (approximate)

    @property
    def size(self) -> int:
        return len(self.text)


@dataclass
class ChunkingResult:
    """Kết quả sau khi chunking một văn bản."""

    source: str                 # tên tài liệu / đường dẫn gốc
    chunk_size: int
    chunk_overlap: int
    total_chunks: int
    chunks: List[Chunk] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Core chunker
# ---------------------------------------------------------------------------

# Thứ tự ưu tiên khi tách: đoạn → dòng → câu → từ → ký tự
_SEPARATORS = ["\n\n", "\n", ". ", " ", ""]


class Chunker:
    """
    Recursive Character Text Splitter.

    Parameters
    ----------
    chunk_size    : số ký tự tối đa mỗi chunk (mặc định 500).
    chunk_overlap : số ký tự trùng lặp giữa các chunk (mặc định 50).
                    Phải nhỏ hơn chunk_size.
    """

    def __init__(self, chunk_size: int = 500, chunk_overlap: int = 50) -> None:
        if chunk_size <= 0:
            raise ValueError(f"chunk_size phải > 0, nhận được {chunk_size}")
        if chunk_overlap < 0:
            raise ValueError(f"chunk_overlap phải >= 0, nhận được {chunk_overlap}")
        if chunk_overlap >= chunk_size:
            raise ValueError(
                f"chunk_overlap ({chunk_overlap}) phải nhỏ hơn "
                f"chunk_size ({chunk_size})"
            )

        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def split(self, text: str, source: str = "") -> ChunkingResult:
        """
        Chia văn bản thành danh sách Chunk.

        Parameters
        ----------
        text   : nội dung văn bản cần chia.
        source : tên tài liệu gốc (dùng để gắn metadata sau này).

        Returns
        -------
        ChunkingResult chứa danh sách Chunk đã được đánh số thứ tự.
        """
        raw_chunks = self._recursive_split(text.strip(), _SEPARATORS)
        merged = self._merge_splits(raw_chunks)

        chunks: List[Chunk] = []
        cursor = 0
        for idx, chunk_text in enumerate(merged):
            # Tìm vị trí xấp xỉ trong văn bản gốc
            char_start = text.find(chunk_text[:20], cursor) if chunk_text else cursor
            if char_start == -1:
                char_start = cursor
            char_end = char_start + len(chunk_text)
            cursor = max(cursor, char_end - self.chunk_overlap)

            chunks.append(
                Chunk(
                    index=idx,
                    text=chunk_text,
                    char_start=char_start,
                    char_end=char_end,
                )
            )

        return ChunkingResult(
            source=source,
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
            total_chunks=len(chunks),
            chunks=chunks,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _recursive_split(self, text: str, separators: List[str]) -> List[str]:
        """
        Tách văn bản theo danh sách separator theo thứ tự ưu tiên.
        Nếu separator hiện tại tạo ra các đoạn > chunk_size,
        tiếp tục đệ quy với separator ưu tiên thấp hơn.
        """
        # Nếu văn bản đã đủ nhỏ, không cần tách nữa
        if len(text) <= self.chunk_size:
            return [text] if text.strip() else []

        # Không còn separator → tách cứng theo chunk_size
        if not separators:
            return self._hard_split(text)

        sep, *rest_seps = separators

        # sep rỗng = tách từng ký tự (last resort)
        if sep == "":
            return self._hard_split(text)

        if sep not in text:
            # separator này không tồn tại trong text → thử cái tiếp theo
            return self._recursive_split(text, rest_seps)

        # Tách theo separator
        parts = text.split(sep)
        result: List[str] = []
        for part in parts:
            part = part.strip()
            if not part:
                continue
            if len(part) <= self.chunk_size:
                result.append(part)
            else:
                # Đoạn con vẫn quá dài → đệ quy với separator kém ưu tiên hơn
                result.extend(self._recursive_split(part, rest_seps))

        return result

    def _hard_split(self, text: str) -> List[str]:
        """Tách cứng theo chunk_size khi không còn separator phù hợp."""
        chunks = []
        start = 0
        while start < len(text):
            end = min(start + self.chunk_size, len(text))
            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)
            start += self.chunk_size - self.chunk_overlap
        return chunks

    def _merge_splits(self, splits: List[str]) -> List[str]:
        """
        Gộp các đoạn nhỏ liền kề lại với nhau nếu tổng kích thước vẫn
        nằm trong chunk_size, tạo ra các chunk "mập" hơn và tiết kiệm
        số lượng chunk. Sliding window với overlap.
        """
        if not splits:
            return []

        merged: List[str] = []
        current_parts: List[str] = []
        current_len = 0

        for part in splits:
            part_len = len(part)
            # Nếu thêm part này vào sẽ vượt quá chunk_size
            if current_parts and current_len + part_len + 1 > self.chunk_size:
                # Lưu chunk hiện tại
                merged.append(" ".join(current_parts))

                # Giữ lại overlap: cắt bỏ phần đầu cho đến khi còn <= overlap
                while current_parts and current_len > self.chunk_overlap:
                    removed = current_parts.pop(0)
                    current_len -= len(removed) + 1  # +1 cho khoảng trắng

            current_parts.append(part)
            current_len += part_len + (1 if current_parts else 0)

        # Flush phần còn lại
        if current_parts:
            merged.append(" ".join(current_parts))

        return [c for c in merged if c.strip()]


# ---------------------------------------------------------------------------
# Factory helper – dùng settings của app
# ---------------------------------------------------------------------------


def make_chunker_from_settings() -> Chunker:
    """Tạo Chunker đọc tham số từ biến môi trường qua Settings."""
    from app.core.config import settings

    return Chunker(
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
    )
