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

    # 2. Normalize paragraph breaks: >= 2 CONSECUTIVE newlines
    # -> replaced by <PARA_BREAK> marker
    text = re.sub(r"\n{2,}", "<PARA_BREAK>", text)

    # 3. Replace remaining single newlines and tabs with spaces
    text = text.replace("\n", " ").replace("\t", " ")

    # 4. Collapse multiple spaces into a single space
    text = re.sub(r" +", " ", text)

    # 5. Restore paragraph breaks and clean up spaces around them
    text = text.replace("<PARA_BREAK>", "\n\n")
    text = re.sub(r" *\n\n *", "\n\n", text)

    # 6. Strip leading/trailing whitespace
    return text.strip()
