from app.services.chunking_service import LangChainMultiChunker


def test_chunking_size_and_overlap_recursive():
    """Test using Recursive strategy to ensure it respects size constraints."""
    chunker = LangChainMultiChunker(
        chunk_size=100, chunk_overlap=20, strategy="recursive"
    )

    # English test case
    text_en = (
        "This is a long English text that is used to test if the "
        "recursive character text splitter splits sentences properly "
        "without cutting words."
    )
    docs_en = chunker.split(text_en, source="en.txt")

    assert len(docs_en) > 1, "Should be split into multiple chunks"
    for doc in docs_en:
        assert len(doc.page_content) <= 100, "Chunk exceeds maximum allowed size"
        assert doc.metadata["source"] == "en.txt", "Source metadata should be preserved"


def test_chunking_vietnamese_text():
    """Test using Vietnamese text with fixed strategy to ensure it splits correctly."""
    chunker = LangChainMultiChunker(chunk_size=50, chunk_overlap=10, strategy="fixed")

    text_vn = (
        "Xin chào các bạn. Đây là một đoạn văn bản tiếng Việt "
        "dùng để thử nghiệm khả năng cắt chuỗi."
    )
    docs_vn = chunker.split(text_vn, source="vn.txt")

    assert len(docs_vn) > 1, "Should be split into multiple chunks"
    for doc in docs_vn:
        assert len(doc.page_content) <= 50, "Chunk exceeds maximum allowed size"


def test_chunking_mixed_text_semantic():
    """Test using semantic (NLTK) strategy with mixed languages."""
    chunker = LangChainMultiChunker(
        chunk_size=200, chunk_overlap=50, strategy="semantic"
    )

    text_mixed = (
        "Welcome to the document ingestion pipeline. "
        "Đây là dự án tự động hoá xử lý tài liệu. "
        "The system will chunk this text effectively using "
        "natural language boundaries. "
        "Chúc các bạn thành công với dự án."
    )
    docs_mixed = chunker.split(text_mixed, source="mixed.txt")

    assert len(docs_mixed) > 0, "Should generate at least one chunk"
    for doc in docs_mixed:
        assert len(doc.page_content) <= 200, "Chunk exceeds maximum allowed size"
