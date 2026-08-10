import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import ocr_service
from app.services.ocr_service import OCRError, ocr_image, ocr_pdf

# ocr_preprocess=False → _preprocess trả ảnh gốc, tránh chạy ImageOps trên ảnh giả.
_FAKE_SETTINGS = SimpleNamespace(
    ocr_languages="vie+eng",
    ocr_dpi=400,
    ocr_preprocess=False,
    ocr_binarize=False,
    ocr_psm=3,
    ocr_oem=1,
)


class _FakeImage:
    """Giả lập đối tượng PIL Image (context manager + load())."""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def load(self):
        pass


class _FakeImageModule:
    """Giả lập module PIL.Image với .open() trả về ảnh giả."""

    def __init__(self, image):
        self._image = image

    def open(self, _path):
        return self._image


def _fake_pytesseract(text: str) -> SimpleNamespace:
    return SimpleNamespace(image_to_string=lambda image, lang, config="": text)


def test_ocr_image_missing_pillow_raises(sample_image: Path, monkeypatch):
    """Thiếu Pillow/pytesseract → OCRError (để FolderReader ghi vào skipped)."""
    monkeypatch.setattr(ocr_service, "Image", None)
    monkeypatch.setattr(ocr_service, "pytesseract", None)
    with pytest.raises(OCRError):
        ocr_image(sample_image)


def test_ocr_image_returns_normalized_text(sample_image: Path, monkeypatch):
    monkeypatch.setattr(ocr_service, "Image", _FakeImageModule(_FakeImage()))
    monkeypatch.setattr(
        ocr_service, "pytesseract", _fake_pytesseract("  Xin chào OCR  ")
    )
    monkeypatch.setattr(ocr_service, "settings", _FAKE_SETTINGS)

    assert ocr_image(sample_image) == "Xin chào OCR"


def test_ocr_image_empty_returns_empty_and_warns(
    sample_image: Path, monkeypatch, caplog
):
    monkeypatch.setattr(ocr_service, "Image", _FakeImageModule(_FakeImage()))
    monkeypatch.setattr(ocr_service, "pytesseract", _fake_pytesseract("   \n  "))
    monkeypatch.setattr(ocr_service, "settings", _FAKE_SETTINGS)

    with caplog.at_level(logging.WARNING):
        assert ocr_image(sample_image) == ""
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_ocr_pdf_missing_poppler_raises(scanned_pdf: Path, monkeypatch):
    monkeypatch.setattr(ocr_service, "convert_from_path", None)
    with pytest.raises(OCRError):
        ocr_pdf(scanned_pdf)


def test_ocr_pdf_returns_blocks_per_page(scanned_pdf: Path, monkeypatch):
    pages = [_FakeImage(), _FakeImage()]
    monkeypatch.setattr(ocr_service, "convert_from_path", lambda p, dpi: pages)
    monkeypatch.setattr(ocr_service, "pytesseract", _fake_pytesseract("page text"))
    monkeypatch.setattr(ocr_service, "settings", _FAKE_SETTINGS)

    assert ocr_pdf(scanned_pdf) == ["page text", "page text"]


def test_ocr_pdf_empty_returns_empty_and_warns(scanned_pdf: Path, monkeypatch, caplog):
    monkeypatch.setattr(ocr_service, "convert_from_path", lambda p, dpi: [_FakeImage()])
    monkeypatch.setattr(ocr_service, "pytesseract", _fake_pytesseract(""))
    monkeypatch.setattr(ocr_service, "settings", _FAKE_SETTINGS)

    with caplog.at_level(logging.WARNING):
        assert ocr_pdf(scanned_pdf) == []
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_preprocess_grayscales_image(sample_image: Path, monkeypatch):
    """_preprocess bật → trả ảnh grayscale (mode 'L') từ ảnh PIL thật."""
    from PIL import Image as PILImage

    monkeypatch.setattr(
        ocr_service,
        "settings",
        SimpleNamespace(ocr_preprocess=True, ocr_binarize=False),
    )
    with PILImage.open(str(sample_image)) as img:
        out = ocr_service._preprocess(img)

    assert out.mode == "L"


def test_preprocess_disabled_returns_original(sample_image: Path, monkeypatch):
    """_preprocess tắt → trả nguyên ảnh gốc (không đụng ImageOps)."""
    from PIL import Image as PILImage

    monkeypatch.setattr(
        ocr_service,
        "settings",
        SimpleNamespace(ocr_preprocess=False, ocr_binarize=False),
    )
    with PILImage.open(str(sample_image)) as img:
        assert ocr_service._preprocess(img) is img
