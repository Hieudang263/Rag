"""
Multi-strategy Chunking Service
============================
Module chia nhỏ văn bản sử dụng thư viện LangChain,
hỗ trợ thay đổi chiến lược qua config.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from langchain_core.documents import Document
from langchain_text_splitters import (
    CharacterTextSplitter,
    NLTKTextSplitter,
    RecursiveCharacterTextSplitter,
)

from app.services.text_processor import clean_extracted_text


class LangChainMultiChunker:
    """
    Chunker hỗ trợ nhiều chiến lược (multi-strategy) dựa trên LangChain.
    """

    def __init__(
        self,
        chunk_size: int = 500,
        chunk_overlap: int = 50,
        strategy: str = "recursive",
    ) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size phải > 0")
        if chunk_overlap < 0:
            raise ValueError("chunk_overlap phải >= 0")
        if chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap phải nhỏ hơn chunk_size")

        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.strategy = strategy.lower()

        # Khởi tạo splitter theo chiến lược tương ứng
        if self.strategy == "fixed":
            # Cắt cứng theo độ dài, không quan tâm biên giới từ/câu nếu không cần
            self.splitter = CharacterTextSplitter(
                separator="",  # Ép cắt tại đúng vị trí character
                chunk_size=self.chunk_size,
                chunk_overlap=self.chunk_overlap,
            )
        elif self.strategy == "semantic":
            # Semantic cơ bản: cắt theo ranh giới câu bằng NLTK
            try:
                self.splitter = NLTKTextSplitter(
                    chunk_size=self.chunk_size,
                    chunk_overlap=self.chunk_overlap,
                )
            except Exception as e:
                # Fallback nếu lỗi NLTK
                print(
                    f"Warning: NLTKTextSplitter failed ({e}). "
                    "Falling back to recursive."
                )
                self.splitter = RecursiveCharacterTextSplitter(
                    chunk_size=self.chunk_size,
                    chunk_overlap=self.chunk_overlap,
                    separators=["\n\n", "\n", ". ", " "],
                )
        else:
            # Mặc định: recursive (an toàn và giữ nguyên từ)
            self.splitter = RecursiveCharacterTextSplitter(
                chunk_size=self.chunk_size,
                chunk_overlap=self.chunk_overlap,
                separators=["\n\n", "\n", ". ", " "],
            )

    def split(self, text: str, source: str = "") -> list[Document]:
        """
        Chia văn bản thành danh sách Document.

        Parameters
        ----------
        text : Nội dung cần chia.
        source : Nguồn của văn bản, sẽ được lưu vào metadata.

        Returns
        -------
        List[Document]: Danh sách các chunk, mỗi chunk là 1 Document
        (page_content, metadata).
        """
        if not text or not text.strip():
            return []

        # Tách văn bản
        chunks = self.splitter.split_text(text.strip())

        # Gói vào Document cùng metadata
        documents = [
            Document(page_content=chunk, metadata={"source": source})
            for chunk in chunks
        ]

        return documents


def make_chunker_from_settings() -> LangChainMultiChunker:
    """Tạo LangChainMultiChunker đọc tham số từ biến môi trường qua Settings."""
    from app.core.config import settings

    return LangChainMultiChunker(
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
        strategy=settings.chunk_strategy,
    )


# ---------------------------------------------------------------------------
# Structured result types
# ---------------------------------------------------------------------------


@dataclass
class ChunkData:
    index: int
    text: str
    size: int
    char_start: int
    char_end: int


@dataclass
class SplitResult:
    source: str
    chunk_size: int
    chunk_overlap: int
    total_chunks: int
    chunks: list[ChunkData] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Chunker — public interface used by controllers
# ---------------------------------------------------------------------------


class Chunker:
    """Thin wrapper around LangChainMultiChunker returning structured SplitResult."""

    def __init__(
        self,
        chunk_size: int = 500,
        chunk_overlap: int = 50,
        strategy: str = "recursive",
    ) -> None:
        self._inner = LangChainMultiChunker(chunk_size, chunk_overlap, strategy)
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def split(self, text: str, source: str = "") -> SplitResult:
        text = clean_extracted_text(text)
        docs = self._inner.split(text, source)
        stripped = text.strip()
        chunks: list[ChunkData] = []
        search_start = 0
        for i, doc in enumerate(docs):
            chunk_text = doc.page_content
            pos = stripped.find(chunk_text, search_start)
            if pos == -1:
                pos = search_start  # fallback: LangChain may strip/normalise whitespace
            char_end = pos + len(chunk_text)
            chunks.append(
                ChunkData(
                    index=i,
                    text=chunk_text,
                    size=len(chunk_text),
                    char_start=pos,
                    char_end=char_end,
                )
            )
            search_start = max(search_start, char_end - self.chunk_overlap)
        return SplitResult(
            source=source,
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
            total_chunks=len(chunks),
            chunks=chunks,
        )
