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


def test_smart_header_splitting():
    """Test header splitting when title phrase is glued with description text across diverse formats."""
    chunker = LangChainMultiChunker(chunk_size=500, chunk_overlap=50)

    # 1. BTL format without punctuation
    text1 = (
        "1. Bài tập lớn số 1 Trong bài tập lớn này, các bạn cần phải tìm hiểu "
        "và đề xuất chính sách an toàn thông tin phù hợp cho cơ sở giáo dục."
    )
    docs1 = chunker.split(text1, source="btl1.txt")
    assert docs1[0].metadata.get("section_title") == "1. Bài tập lớn số 1"
    assert "Trong bài tập lớn này" in docs1[0].page_content

    # 2. Numbered section with title
    text2 = (
        "2.1. Cấu trúc hệ thống Hệ thống bao gồm 3 thành phần chính được kết nối qua API "
        "để xử lý tài liệu và phân phối dữ liệu cho người dùng."
    )
    docs2 = chunker.split(text2, source="sys.txt")
    assert docs2[0].metadata.get("section_title") == "2.1. Cấu trúc hệ thống"
    assert "Hệ thống bao gồm 3 thành phần chính" in docs2[0].page_content

    # 3. Legal article format with period
    text3 = (
        "Điều 5. Phạm vi điều chỉnh. Luật này quy định về an toàn thông tin mạng "
        "và các biện pháp bảo vệ hệ thống thông tin quốc gia."
    )
    docs3 = chunker.split(text3, source="law.txt")
    assert docs3[0].metadata.get("section_title") == "Điều 5."
    assert "Phạm vi điều chỉnh. Luật này quy định" in docs3[0].page_content

    # 4. Chapter format with colon
    text4 = (
        "Chương 1: Tổng quan tài liệu Tài liệu này trình bày các định nghĩa cơ bản "
        "về an ninh mạng và kiến trúc bảo mật hệ thống thông tin."
    )
    docs4 = chunker.split(text4, source="chapter.txt")
    assert docs4[0].metadata.get("section_title") == "Chương 1:"
    assert (
        "Tổng quan tài liệu Tài liệu này trình bày các định nghĩa"
        in docs4[0].page_content
    )

    # 5. Long story paragraph with glued numbered title (Tam Quốc Diễn Nghĩa thời @ format)
    text5 = (
        "3. Anh ta là th ợ đóng đai thùng Kh ổng Dung xuất thân từ giảng vi ên đại học, "
        "nổi tiếng l à h ọc rộng t ài cao và đ ức trọng. Sau khi rời trường, Khổng Dung làm c ố vấn "
        "cho tổng công ty Đông Hán do T ào Tháo lãnh đạo. Câu chuyện Khổng Dung nhường lê..."
    )
    docs5 = chunker.split(text5, source="tamquoc.txt")
    assert docs5[0].metadata.get("section_title") == "3. Anh ta là th ợ đóng đai thùng"
    assert "Kh ổng Dung xuất thân từ giảng vi ên đại học" in docs5[0].page_content


def test_chunking_skips_regex_when_markdown_heading_already_present():
    """Khi parser đã gắn '#' thật (style DOCX / bookmark PDF), chunker dùng thẳng
    tiêu đề đó thay vì chạy lại normalize_markdown_headers() bằng regex từ khóa.

    Tiêu đề dưới đây cố tình KHÔNG khớp bất kỳ pattern nào trong
    header_keywords.json (không phải "Chương/Điều/Phần...", không đánh số) —
    nếu chunker vẫn nhận ra section_title đúng nghĩa là nó tin vào dấu '#' có sẵn,
    không phải đoán qua regex.
    """
    chunker = LangChainMultiChunker(chunk_size=500, chunk_overlap=50)

    text = (
        "# Zebra Configuration Notes\n\n"
        "Nội dung phần một nói về cấu hình chung của hệ thống giám sát.\n\n"
        "## Widget Calibration\n\n"
        "Nội dung phần hai mô tả cách hiệu chỉnh thiết bị đo lường."
    )
    docs = chunker.split(text, source="styled.txt")

    section_titles = {d.metadata.get("section_title") for d in docs}
    assert "Zebra Configuration Notes" in section_titles
    assert "Zebra Configuration Notes > Widget Calibration" in section_titles


def test_chunking_still_uses_regex_when_no_markdown_heading():
    """Văn bản thuần (không có '#' sẵn, vd nhánh OCR) vẫn thoái lui về regex cũ."""
    chunker = LangChainMultiChunker(chunk_size=500, chunk_overlap=50)

    text = "2.1. Cấu trúc hệ thống Hệ thống bao gồm 3 thành phần chính."
    docs = chunker.split(text, source="ocr.txt")

    assert docs[0].metadata.get("section_title") == "2.1. Cấu trúc hệ thống"
