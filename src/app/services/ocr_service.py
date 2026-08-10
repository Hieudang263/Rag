"""
OCR Service
===========
Trích text từ ảnh và PDF bản scan bằng Tesseract (pytesseract).

Contract:
  - ``ocr_image`` trả ``str`` (đã NFC-normalize); ``""`` nếu ảnh không có text.
  - ``ocr_pdf`` render từng trang PDF → ảnh rồi OCR, trả ``list[str]`` các block
    không rỗng.
  - Thiếu binary ``tesseract``/``poppler`` hoặc lỗi engine → raise ``OCRError``
    (kế thừa ``ParserError`` để ``FolderReader`` bắt và ghi vào danh sách skip).

Phụ thuộc binary hệ thống (cài trong Dockerfile): ``tesseract-ocr`` (+ gói ngôn ngữ
``vie``/``eng``) và ``poppler-utils`` (cho ``pdf2image``).
"""

from __future__ import annotations

import concurrent.futures
import logging
import os
import unicodedata
from pathlib import Path

from app.core.config import settings
from app.services.parser_service import ParserError

# Import có bảo vệ: cho phép import module (và mock trong test) ngay cả khi
# package/binary chưa được cài trong môi trường.
try:
    import pytesseract
    from PIL import Image, ImageOps
except ImportError:  # pragma: no cover - phụ thuộc môi trường
    pytesseract = None
    Image = None
    ImageOps = None

try:
    from pdf2image import convert_from_path
except ImportError:  # pragma: no cover - phụ thuộc môi trường
    convert_from_path = None

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tiff", ".bmp"}


class OCRError(ParserError):
    """Lỗi khi chạy OCR (thiếu binary tesseract/poppler hoặc engine fail)."""


def _normalize(text: str) -> str:
    """Chuẩn hóa Unicode về NFC và strip khoảng trắng thừa."""
    return unicodedata.normalize("NFC", text).strip()


def _preprocess(image):
    """
    Tiền xử lý ảnh trước khi OCR để tăng độ chính xác:
      - grayscale + autocontrast (chuẩn hóa độ tương phản).
      - tùy chọn nhị phân hóa (binarize) nếu ``OCR_BINARIZE`` bật.
    Trả ảnh gốc nếu ``OCR_PREPROCESS`` tắt.
    """
    if not settings.ocr_preprocess or ImageOps is None:
        return image
    gray = ImageOps.autocontrast(ImageOps.grayscale(image))
    if settings.ocr_binarize:
        gray = gray.point(lambda x: 255 if x > 180 else 0)
    return gray


def _ocr_pil_image(image) -> str:
    """OCR một đối tượng PIL Image, trả text đã normalize (có thể là chuỗi rỗng)."""
    if pytesseract is None:
        raise OCRError("pytesseract/Pillow chưa được cài đặt.")
    image = _preprocess(image)
    cfg = (
        f"--oem {settings.ocr_oem} --psm {settings.ocr_psm} "
        "-c preserve_interword_spaces=1"
    )
    try:
        raw = pytesseract.image_to_string(
            image, lang=settings.ocr_languages, config=cfg
        )
    except Exception as exc:  # TesseractNotFoundError, lỗi ngôn ngữ, v.v.
        logger.warning("OCR thất bại: %s", exc)
        raise OCRError(f"OCR thất bại: {exc}") from exc
    return _normalize(raw)


def ocr_image(path: str | Path) -> str:
    """
    OCR một file ảnh độc lập.

    Returns
    -------
    str: text đã NFC-normalize; ``""`` nếu ảnh không có text.

    Raises
    ------
    OCRError: Thiếu binary/thư viện hoặc không mở/đọc được ảnh.
    """
    path = Path(path)
    if Image is None:
        raise OCRError("Pillow chưa được cài đặt.")
    try:
        with Image.open(str(path)) as image:
            image.load()
            text = _ocr_pil_image(image)
    except OCRError:
        raise
    except Exception as exc:  # ảnh hỏng / không mở được
        logger.warning("Không mở được ảnh '%s': %s", path.name, exc)
        raise OCRError(f"Không đọc được ảnh '{path.name}': {exc}") from exc

    if not text:
        logger.warning("'%s' không OCR được text nào → trả ''", path.name)
    return text


def ocr_pdf(path: str | Path) -> list[str]:
    """
    Render từng trang PDF → ảnh (pdf2image) rồi OCR bằng tesseract.

    Returns
    -------
    list[str]: text mỗi trang (đã NFC-normalize), bỏ trang rỗng. ``[]`` nếu không
    OCR được text nào.

    Raises
    ------
    OCRError: Thiếu binary poppler/tesseract hoặc lỗi khi render/OCR.
    """
    path = Path(path)
    if convert_from_path is None:
        raise OCRError("pdf2image chưa được cài đặt.")
    try:
        images = convert_from_path(str(path), dpi=settings.ocr_dpi)
    except Exception as exc:  # PDFInfoNotInstalledError (thiếu poppler), v.v.
        logger.warning("Không render được PDF '%s' để OCR: %s", path.name, exc)
        raise OCRError(f"Không render được PDF '{path.name}': {exc}") from exc

    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    max_workers = min(len(images), os.cpu_count() or 4) if images else 1
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        blocks = [t for t in executor.map(_ocr_pil_image, images) if t]
    if not blocks:
        logger.warning("'%s' OCR không ra text nào → trả []", path.name)
    return blocks
