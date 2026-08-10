"""
Pytest fixtures dùng chung: sinh file mẫu PDF/DOCX tại runtime để test parser mà không
cần commit file nhị phân vào repo.
"""

from __future__ import annotations

import os

# Tắt Semantic Response Cache cho toàn bộ unit test, TRƯỚC khi app.core.config
# được import (Settings đọc env ngay lúc khởi tạo class).
# Lý do: cache cần Ollama (embed câu hỏi) + Qdrant. Chạy test ngoài Docker thì
# OLLAMA_URL trỏ tới hostname 'ollama' không resolve được, và DNS lookup hỏng
# tốn ~10s mà timeout tầng HTTP KHÔNG cắt được (getaddrinfo là call blocking) —
# đủ để kéo suite từ ~26s lên ~4 phút. Test nào cần cache thì bật lại tường minh.
os.environ.setdefault("SEMANTIC_CACHE_ENABLED", "false")

from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from docx import Document as DocxDocument  # noqa: E402
from PIL import Image as PILImage  # noqa: E402
from pypdf import PdfWriter  # noqa: E402

PDF_SAMPLE_TEXT = "Hello Parser Test PDF 123"
DOCX_PARAGRAPHS = [
    "Xin chào, đây là tài liệu DOCX dùng để test parser.",
    "This is the second paragraph in English.",
]


def _build_text_pdf(text: str) -> bytes:
    """Dựng một PDF text-based tối giản, hợp lệ (xref offset tính chính xác)."""
    content = f"BT /F1 24 Tf 72 700 Td ({text}) Tj ET".encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length "
        + str(len(content)).encode()
        + b" >>\nstream\n"
        + content
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]

    pdf = b"%PDF-1.4\n"
    offsets: list[int] = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(pdf))
        pdf += str(i).encode() + b" 0 obj\n" + body + b"\nendobj\n"

    xref_pos = len(pdf)
    size = len(objs) + 1
    pdf += b"xref\n0 " + str(size).encode() + b"\n"
    pdf += b"0000000000 65535 f \n"
    for off in offsets:
        pdf += f"{off:010d} 00000 n \n".encode()
    pdf += b"trailer\n<< /Size " + str(size).encode() + b" /Root 1 0 R >>\n"
    pdf += b"startxref\n" + str(xref_pos).encode() + b"\n%%EOF"
    return pdf


@pytest.fixture
def pdf_sample_text() -> str:
    return PDF_SAMPLE_TEXT


@pytest.fixture
def docx_paragraphs() -> list[str]:
    return DOCX_PARAGRAPHS


@pytest.fixture
def sample_pdf(tmp_path: Path) -> Path:
    """PDF text-based có thể trích được text."""
    path = tmp_path / "sample.pdf"
    path.write_bytes(_build_text_pdf(PDF_SAMPLE_TEXT))
    return path


@pytest.fixture
def scanned_pdf(tmp_path: Path) -> Path:
    """PDF hợp lệ nhưng không có text layer (mô phỏng bản scan)."""
    path = tmp_path / "scanned.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with path.open("wb") as fh:
        writer.write(fh)
    return path


@pytest.fixture
def sample_docx(tmp_path: Path) -> Path:
    """DOCX với vài paragraph tiếng Việt + tiếng Anh."""
    path = tmp_path / "sample.docx"
    doc = DocxDocument()
    for para in DOCX_PARAGRAPHS:
        doc.add_paragraph(para)
    doc.save(str(path))
    return path


@pytest.fixture
def empty_docx(tmp_path: Path) -> Path:
    """DOCX không có nội dung text nào."""
    path = tmp_path / "empty.docx"
    DocxDocument().save(str(path))
    return path


@pytest.fixture
def sample_image(tmp_path: Path) -> Path:
    """File ảnh PNG hợp lệ để test nhánh OCR (OCR thực tế được mock trong test)."""
    path = tmp_path / "sample.png"
    PILImage.new("RGB", (8, 8), color="white").save(str(path))
    return path


@pytest.fixture
def corrupt_pdf(tmp_path: Path) -> Path:
    """File .pdf chứa byte rác → pypdf ném PdfReadError."""
    path = tmp_path / "corrupt.pdf"
    path.write_bytes(b"%PDF-1.4 this is not a valid pdf body \x00\x01\x02")
    return path


@pytest.fixture(autouse=True)
def disable_reranker(mocker):
    """Vô hiệu hoá reranker trong mọi bài test (trừ khi test trực tiếp reranker) để tránh tải model FastEmbed."""
    from app.services.reranker import NullReranker

    mocker.patch("app.services.reranker.get_reranker", return_value=NullReranker())


@pytest.fixture(autouse=True)
def mock_qdrant_count_points(mocker):
    """
    Mock global để chặn các truy vấn đến Qdrant khi kiểm tra index rỗng.
    Giúp vượt qua bài kiểm tra Graceful empty-index handling (Task 3.4.1)
    mà không cần Qdrant thật đang chạy ở môi trường local.
    """
    mocker.patch(
        "app.services.rag_service.QdrantClient.count_points",
        return_value=10,
    )
