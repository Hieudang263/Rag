"""
Unit tests cho chunking_service.py – Task 1.12
================================================
Chạy: python -m pytest tests/ -v
"""
from __future__ import annotations

import pytest

# Thêm src vào path để import được app.*
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from app.services.chunking_service import Chunk, Chunker, ChunkingResult


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def short_text() -> str:
    return "Đây là một câu ngắn."


@pytest.fixture
def medium_text() -> str:
    return (
        "Đoạn một nói về Docker và containerization.\n\n"
        "Đoạn hai nói về FastAPI và REST API design.\n\n"
        "Đoạn ba nói về Qdrant và vector database.\n\n"
        "Đoạn bốn nói về Ollama và local LLM serving."
    )


@pytest.fixture
def long_text() -> str:
    # ~2000 ký tự để buộc chunking xảy ra nhiều lần
    sentence = "Đây là một câu dài để kiểm thử chunking với overlap. "
    return sentence * 40


# ---------------------------------------------------------------------------
# Test: Chunker initialization
# ---------------------------------------------------------------------------


class TestChunkerInit:
    def test_valid_init(self):
        c = Chunker(chunk_size=100, chunk_overlap=10)
        assert c.chunk_size == 100
        assert c.chunk_overlap == 10

    def test_default_values(self):
        c = Chunker()
        assert c.chunk_size == 500
        assert c.chunk_overlap == 50

    def test_zero_overlap_allowed(self):
        c = Chunker(chunk_size=100, chunk_overlap=0)
        assert c.chunk_overlap == 0

    def test_invalid_chunk_size_zero(self):
        with pytest.raises(ValueError, match="chunk_size phải > 0"):
            Chunker(chunk_size=0)

    def test_invalid_chunk_size_negative(self):
        with pytest.raises(ValueError, match="chunk_size phải > 0"):
            Chunker(chunk_size=-1)

    def test_negative_overlap(self):
        with pytest.raises(ValueError, match="chunk_overlap phải >= 0"):
            Chunker(chunk_size=100, chunk_overlap=-5)

    def test_overlap_equal_chunk_size_raises(self):
        with pytest.raises(ValueError, match="phải nhỏ hơn"):
            Chunker(chunk_size=100, chunk_overlap=100)

    def test_overlap_greater_than_chunk_size_raises(self):
        with pytest.raises(ValueError, match="phải nhỏ hơn"):
            Chunker(chunk_size=100, chunk_overlap=150)


# ---------------------------------------------------------------------------
# Test: Văn bản ngắn hơn chunk_size
# ---------------------------------------------------------------------------


class TestShortText:
    def test_short_text_returns_one_chunk(self, short_text):
        c = Chunker(chunk_size=200, chunk_overlap=20)
        result = c.split(short_text, source="short.txt")
        assert result.total_chunks == 1
        assert result.chunks[0].text == short_text.strip()

    def test_empty_text_returns_zero_chunks(self):
        c = Chunker(chunk_size=100, chunk_overlap=10)
        result = c.split("   ")
        assert result.total_chunks == 0
        assert result.chunks == []

    def test_result_metadata(self, short_text):
        c = Chunker(chunk_size=200, chunk_overlap=20)
        result = c.split(short_text, source="doc.md")
        assert isinstance(result, ChunkingResult)
        assert result.source == "doc.md"
        assert result.chunk_size == 200
        assert result.chunk_overlap == 20


# ---------------------------------------------------------------------------
# Test: Chunking logic
# ---------------------------------------------------------------------------


class TestChunkingLogic:
    def test_multiple_paragraphs_split_correctly(self, medium_text):
        c = Chunker(chunk_size=60, chunk_overlap=10)
        result = c.split(medium_text)
        assert result.total_chunks >= 2

    def test_no_empty_chunks(self, long_text):
        c = Chunker(chunk_size=100, chunk_overlap=20)
        result = c.split(long_text)
        for chunk in result.chunks:
            assert chunk.text.strip() != "", f"Chunk {chunk.index} rỗng!"

    def test_no_chunk_exceeds_size(self, long_text):
        chunk_size = 150
        c = Chunker(chunk_size=chunk_size, chunk_overlap=20)
        result = c.split(long_text)
        for chunk in result.chunks:
            assert chunk.size <= chunk_size + 5, (
                f"Chunk {chunk.index} vượt kích thước: {chunk.size} > {chunk_size}"
            )

    def test_chunk_index_is_sequential(self, long_text):
        c = Chunker(chunk_size=100, chunk_overlap=10)
        result = c.split(long_text)
        for expected_idx, chunk in enumerate(result.chunks):
            assert chunk.index == expected_idx

    def test_total_chunks_matches_list_length(self, long_text):
        c = Chunker(chunk_size=100, chunk_overlap=10)
        result = c.split(long_text)
        assert result.total_chunks == len(result.chunks)

    def test_chunk_size_attribute_is_correct(self, long_text):
        c = Chunker(chunk_size=200, chunk_overlap=30)
        result = c.split(long_text)
        for chunk in result.chunks:
            assert chunk.size == len(chunk.text)


# ---------------------------------------------------------------------------
# Test: Deduplication – nội dung giống nhau ra cùng 1 tập chunk
# ---------------------------------------------------------------------------


class TestIdempotency:
    def test_same_input_same_output(self, medium_text):
        c = Chunker(chunk_size=80, chunk_overlap=15)
        r1 = c.split(medium_text)
        r2 = c.split(medium_text)
        assert [ch.text for ch in r1.chunks] == [ch.text for ch in r2.chunks]


# ---------------------------------------------------------------------------
# Test: chunk_size = 1 (extreme case)
# ---------------------------------------------------------------------------


class TestEdgeCases:
    def test_chunk_size_1_overlap_0(self):
        """Mỗi ký tự là một chunk khi chunk_size=1."""
        c = Chunker(chunk_size=1, chunk_overlap=0)
        text = "abc"
        result = c.split(text)
        # Kết quả có thể khác nhau tùy merge, nhưng không được crash
        assert result.total_chunks >= 1

    def test_source_preserved(self):
        c = Chunker(chunk_size=50, chunk_overlap=5)
        result = c.split("Nội dung", source="my_file.pdf")
        assert result.source == "my_file.pdf"

    def test_whitespace_only_text(self):
        c = Chunker(chunk_size=100, chunk_overlap=10)
        result = c.split("\n\n\n\t\t  ")
        assert result.total_chunks == 0
