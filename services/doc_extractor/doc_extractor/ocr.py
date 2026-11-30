"""Локальный движок OCR на CPU для распознавания сканов PDF (rus+eng, ФТ-08, НТ-01)."""

from __future__ import annotations

import shutil
from typing import Protocol, runtime_checkable

from PIL import Image, ImageOps

from .models import ExtractionError, ExtractionErrorCode


@runtime_checkable
class OcrEngine(Protocol):
    """Интерфейс локального распознавания текста с растрового изображения страницы."""

    def is_available(self) -> bool: ...

    def recognize(self, image: Image.Image, languages: str = "rus+eng") -> str: ...


class TesseractOcrEngine:
    """Реализация локального CPU OCR на базе Tesseract (поддержка русского и английского языков)."""

    def __init__(self, tesseract_cmd: str | None = None, psm: int = 3) -> None:
        self.tesseract_cmd = tesseract_cmd or shutil.which("tesseract")
        self.psm = psm

    def is_available(self) -> bool:
        return bool(self.tesseract_cmd)

    @staticmethod
    def preprocess_image(image: Image.Image) -> Image.Image:
        """Базовая предобработка скана: перевод в оттенки серого и автоконтраст."""
        gray = image.convert("L")
        return ImageOps.autocontrast(gray)

    def recognize(self, image: Image.Image, languages: str = "rus+eng") -> str:
        if not self.is_available():
            raise ExtractionError(
                ExtractionErrorCode.OCR_UNAVAILABLE,
                "Локальный движок Tesseract OCR не найден в PATH.",
            )
        try:
            import pytesseract

            if self.tesseract_cmd:
                pytesseract.pytesseract.tesseract_cmd = self.tesseract_cmd

            processed = self.preprocess_image(image)
            text = pytesseract.image_to_string(
                processed,
                lang=languages,
                config=f"--oem 3 --psm {self.psm}",
            )
            return text.strip()
        except ExtractionError:
            raise
        except Exception as exc:
            raise ExtractionError(
                ExtractionErrorCode.OCR_FAILED,
                f"Ошибка распознавания OCR: {exc}",
            ) from exc


class UnavailableOcrEngine:
    """Заглушка OCR при явном отключении распознавания сканов в конфигурации."""

    def is_available(self) -> bool:
        return False

    def recognize(self, image: Image.Image, languages: str = "rus+eng") -> str:
        raise ExtractionError(
            ExtractionErrorCode.OCR_UNAVAILABLE,
            "OCR отключён конфигурацией.",
        )
