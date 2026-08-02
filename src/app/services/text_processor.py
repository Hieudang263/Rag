import re


def clean_extracted_text(text: str) -> str:
    """
    Chuẩn hóa văn bản thô trích xuất từ PDF/DOCX trước khi đưa vào Chunking.
    Tránh hiện tượng phân tán ngữ nghĩa (Semantic Noise) do các ký tự rác.

    Các bước xử lý:
    1. Giữ cấu trúc đoạn văn (\n\n) để không ghép dính các đoạn khác nhau.
    2. Chuyển đổi mọi ký tự xuống dòng rải rác (\n), dấu tab (\t) thành khoảng trắng.
    3. Loại bỏ khoảng trắng thừa trước dấu câu (vd: 'updates , and' -> 'updates, and').
    4. Gom khoảng trắng kép thành khoảng trắng đơn.
    5. Xóa khoảng trắng ở đầu và cuối chuỗi.
    """
    if not text:
        return ""

    # 1. Xóa khoảng trắng thừa trước và sau các dấu câu thông dụng
    text = re.sub(r"\s+([,.\!?:;])\s+", r"\1 ", text)
    # Lọc nốt nếu dấu câu ở cuối chuỗi (không có khoảng trắng sau)
    text = re.sub(r"\s+([,.\!?:;])", r"\1", text)

    # 2. Bảo vệ tiêu đề Markdown (#): đảm bảo sau mỗi dòng tiêu đề có ngắt đoạn (\n\n) để không gộp với văn bản bên dưới
    # (Nhận diện tiêu đề chi tiết do normalize_markdown_headers() trong chunking_service xử lý)
    text = re.sub(r"(?m)^(\s*#{1,6}\s.*)$", r"\1\n\n", text)

    # 3. Bảo vệ dòng danh sách (- * +), dòng bảng biểu (chứa |), mục số (1. 2.) để không bị gộp thành 1 dòng đơn
    text = re.sub(r"\n(?=\s*(?:[-*+]\s|\d+[\.\)]\s|\d+\s*\||\|))", "\n\n", text)

    # 4. Normalize paragraph breaks: >= 2 CONSECUTIVE newlines -> <PARA_BREAK>
    text = re.sub(r"\n{2,}", "<PARA_BREAK>", text)

    # 5. Replace remaining single newlines and tabs with spaces
    text = text.replace("\n", " ").replace("\t", " ")

    # 6. Collapse multiple spaces into a single space
    text = re.sub(r" +", " ", text)

    # 6.5 Sửa lỗi font chữ tiếng Việt bị tách rời giữa từ (vd: "th ợ" -> "thợ", "Kh ổng" -> "Khổng", "vi ên" -> "viên") do lỗi kerning trong PDF
    text = re.sub(
        r"\b([b-df-hj-np-tv-zđ]|gh|gi|kh|ngh|ng|nh|ph|qu|th|tr|ch|vi|li|mi|ni|pi|ti|si|di|ki|hi|ri)\s+([a-zà-ỹ]*[à-ỹá-ỵ][a-zà-ỹ]*)\b",
        r"\1\2",
        text,
        flags=re.IGNORECASE,
    )

    # 7. Restore paragraph breaks and clean up spaces around them
    text = text.replace("<PARA_BREAK>", "\n\n")
    text = re.sub(r" *\n\n *", "\n\n", text)

    # 8. Strip leading/trailing whitespace
    return text.strip()
