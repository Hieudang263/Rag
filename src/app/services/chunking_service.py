"""
Multi-strategy Chunking Service
============================
Module chia nhỏ văn bản sử dụng thư viện LangChain,
hỗ trợ thay đổi chiến lược qua config.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from langchain_core.documents import Document
from langchain_text_splitters import (
    CharacterTextSplitter,
    MarkdownHeaderTextSplitter,
    NLTKTextSplitter,
    RecursiveCharacterTextSplitter,
)

from app.services.text_processor import clean_extracted_text


def normalize_markdown_headers(text: str) -> str:
    """
    Chuẩn hóa các dòng tiêu đề theo cấp độ phân cấp động từ đa dạng nguồn tài liệu:
    - Cấp 1 (#): "Chương X", "Phần Y", "Bài Z", từ khóa lớn ("Tài liệu tham khảo", "Kết luận", "Mục lục"), số La Mã "I. ", "II. ", số đơn "1. ", "2. "
    - Cấp 2 (##): số 2 cấp "1.1. ", "2.2. ", hoặc chữ cái "a) ", "b) ", "a. "
    - Cấp 3 (###): số 3 cấp "1.1.1. ", "2.2.1. "
    - Cấp 4 (####): số 4 cấp trở lên "1.1.1.1. ", "2.2.1.1. "
    """
    if not text:
        return text
    lines = text.splitlines()
    out_lines = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            out_lines.append(line)
            continue

        # 0. Tách tiêu đề dính liền với đoạn văn trên cùng 1 dòng (bất kỳ số thứ tự hoặc từ khóa cấu trúc nào)
        upper_vn = r"[A-ZÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚÝĂĐĨŨƠƯẠẢẤẦẨẪẬẮẰẲẴẶẸẺẼẾỀỂỄỆỈỊỌỎỐỒỔỖỘỚỜỞỠỢỤỦỨỪỬỮỰỲỴỶỸ]"
        m_split = re.match(
            rf"^((?:(?:[IVXLCDM]+\.|\d+(?:\.\d+)*\.?|[a-z][\)\.])\s+|(?:(?i:Chương|Bài|Phần|Mục|Điều|Khoản|Câu|Phụ\s+lục|Tài\s+liệu|Kết\s+luận|Tổng\s+quan))(?:\s+[\w\d]+)?\s+)(?:[^.:!?\n]{{1,70}}?[.:](?=\s+{upper_vn})|(?:\S+\s+){{1,8}}?(?:\d+|[A-Za-zÀ-Ỹà-ỹ0-9]+)))\s+({upper_vn}.{{10,}})",
            stripped,
        )
        if m_split:
            h_part, r_part = m_split.group(1).strip(), m_split.group(2).strip()
            if len(h_part) <= 80:
                out_lines.append(f"# {h_part}")
                if r_part:
                    out_lines.append(r_part)
                continue

        # 1. Từ khóa cấu trúc lớn -> Cấp 1 (#)
        if (
            re.match(
                r"^(Chương\s+\d+|Bài\s+tập\s+lớn|Phần\s+\d+|Tài\s+liệu\s+tham\s+khảo|Kết\s+luận|Mục\s+lục|Lời\s+nói\s+đầu|Lời\s+mở\s+đầu|Tổng\s+quan|Phụ\s+lục|Kính\s+gửi:?.*|Danh\s+sách\s+.*|Thông\s+báo\s+.*|Quyết\s+định\s+.*|Báo\s+cáo\s+.*|Thư\s+mời\s+.*|Biên\s+bản\s+.*|Hợp\s+đồng\s+.*)",
                stripped,
                re.IGNORECASE,
            )
            and len(stripped) <= 100
        ):
            out_lines.append(f"# {stripped}")
            continue

        # 2. Số La Mã: "I. ", "II. ", ... -> Cấp 1 (#)
        if re.match(r"^(?:[IVXLCDM]+\.)\s+[A-ZÀ-Ỹ].*", stripped) and len(stripped) <= 100:
            out_lines.append(f"# {stripped}")
            continue

        # 3. Tiêu đề số phân cấp (ví dụ: "1. ", "2.1. ", "2.2.1. ") -> yêu cầu theo sau là chữ cái hoa [A-ZÀ-Ỹ] (tránh nhầm số thứ tự trong bảng TT | Mã SV)
        m_num = re.match(r"^((?:\d+\.)+)(?:\d+)?\s+([A-ZÀ-Ỹ].*)", stripped)
        if m_num and len(stripped) <= 100:
            prefix = m_num.group(1)
            dot_count = prefix.count(".")
            level = min(max(dot_count, 1), 4)
            out_lines.append(f"{'#' * level} {stripped}")
            continue

        # 4. Tiêu đề dạng chữ cái "a) ", "b) ", "c) " hoặc "a. ", "b. " -> Cấp 2 (##)
        if re.match(r"^[a-z](?:\)|\.)\s+[A-ZÀ-Ỹ0-9].*", stripped) and len(stripped) <= 100:
            out_lines.append(f"## {stripped}")
            continue

        out_lines.append(line)
    return "\n".join(out_lines)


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
                    separators=["\n\n", "\n", "|", ". ", " ", ""],
                )
        else:
            # Mặc định: recursive (an toàn và giữ nguyên từ)
            self.splitter = RecursiveCharacterTextSplitter(
                chunk_size=self.chunk_size,
                chunk_overlap=self.chunk_overlap,
                separators=["\n\n", "\n", "|", ". ", " ", ""],
            )

    def _enforce_max_size(self, chunks: list[str]) -> list[str]:
        """Cắt lại những chunk vượt quá 120% chunk_size bằng fallback splitter."""
        result = []
        for sc in chunks:
            if len(sc) > self.chunk_size * 1.2:
                fallback = RecursiveCharacterTextSplitter(
                    chunk_size=self.chunk_size,
                    chunk_overlap=self.chunk_overlap,
                    separators=["\n\n", "\n", "|", ". ", " ", ""],
                )
                result.extend(fallback.split_text(sc))
            else:
                result.append(sc)
        return result

    def split(self, text: str, source: str = "") -> list[Document]:
        """
        Chia văn bản thành danh sách Document, tự động nhận diện tiêu đề Markdown / số mục
        và gắn tiêu đề (Contextual Prepend) vào từng chunk trên RAM.
        """
        if not text or not text.strip():
            return []

        # 1) Chuẩn hóa tiêu đề về dạng Markdown '# ' trên RAM
        norm_text = normalize_markdown_headers(text.strip())

        # 2) Kiểm tra có tiêu đề Markdown không
        if "# " in norm_text or "## " in norm_text:
            headers_to_split_on = [
                ("#", "Header 1"),
                ("##", "Header 2"),
                ("###", "Header 3"),
                ("####", "Header 4"),
            ]
            md_splitter = MarkdownHeaderTextSplitter(
                headers_to_split_on=headers_to_split_on,
                strip_headers=True,
            )
            md_docs = md_splitter.split_text(norm_text)

            documents: list[Document] = []
            for doc in md_docs:
                header_parts = [
                    doc.metadata[k]
                    for k in ["Header 1", "Header 2", "Header 3", "Header 4"]
                    if k in doc.metadata and doc.metadata[k]
                ]
                header_prefix = (
                    f"[Tiêu đề: {' > '.join(header_parts)}]\n\n"
                    if header_parts
                    else ""
                )
                sub_chunks = self._enforce_max_size(
                    self.splitter.split_text(doc.page_content)
                )
                for chunk_str in sub_chunks:
                    full_text = (
                        f"{header_prefix}{chunk_str}".strip()
                        if header_prefix
                        else chunk_str.strip()
                    )
                    meta = dict(doc.metadata)
                    meta["source"] = source
                    if header_parts:
                        meta["section_title"] = " > ".join(header_parts)
                    documents.append(
                        Document(page_content=full_text, metadata=meta)
                    )
            if documents:
                return documents

        # Fallback nếu không có tiêu đề nào
        chunks = self._enforce_max_size(self.splitter.split_text(norm_text))
        return [
            Document(page_content=chunk, metadata={"source": source})
            for chunk in chunks
        ]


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
