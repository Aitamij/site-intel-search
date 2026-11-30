"""Модели данных и коды ошибок подсистемы извлечения текста из документов (ФТ-07, ФТ-08, НТ-03)."""

from __future__ import annotations

from enum import StrEnum
from typing import Optional
from pydantic import BaseModel, Field

from site_search_common.schemas import DocumentFormat


class ExtractionErrorCode(StrEnum):
    """Классификатор ошибок обработки вложений для фиксации в журнале задания (НТ-03, НТ-04)."""

    FILE_TOO_LARGE = "file_too_large"
    UNSUPPORTED_FORMAT = "unsupported_format"
    TIMEOUT = "extraction_timeout"
    CORRUPTED_FILE = "corrupted_file"
    ENCRYPTED_FILE = "encrypted_file"
    OCR_UNAVAILABLE = "ocr_unavailable"
    OCR_FAILED = "ocr_failed"
    CONVERTER_UNAVAILABLE = "converter_unavailable"
    EMPTY_CONTENT = "empty_content"
    INTERNAL_ERROR = "internal_error"


class ExtractionError(Exception):
    """Структурированное исключение этапа извлечения текста из документа."""

    def __init__(self, code: ExtractionErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ExtractorConfig(BaseModel):
    """Конфигурация ограничений и параметров распознавания подсистемы извлечения."""

    max_file_size_bytes: int = Field(default=25 * 1024 * 1024, ge=1024)
    timeout_seconds: float = Field(default=45.0, ge=1.0)
    max_pdf_pages: int = Field(default=200, ge=1)
    ocr_enabled: bool = Field(default=True)
    ocr_languages: str = Field(default="rus+eng")
    ocr_render_dpi: int = Field(default=200, ge=72, le=400)
    min_text_layer_chars: int = Field(default=40, ge=1)
    min_readable_ratio: float = Field(default=0.55, ge=0.0, le=1.0)


class PageText(BaseModel):
    """Извлечённый текст отдельной страницы документа (или всего файла без пагинации)."""

    page_number: Optional[int] = Field(
        default=None, description="Номер страницы (1-based для PDF, None для DOCX/ODT/RTF/DOC)"
    )
    text: str = Field(..., description="Нормализованный текст страницы")
    is_ocr: bool = Field(default=False, description="Текст получен через OCR на CPU")


class ExtractedDocument(BaseModel):
    """Унифицированный результат извлечения текста, передаваемый в конвейер чанкинга (ФТ-07, ФТ-09)."""

    source_url: str
    parent_url: Optional[str] = None
    title: str
    source_format: DocumentFormat
    pages: list[PageText] = Field(default_factory=list)
    content_hash: str = ""
    total_chars: int = 0
    ocr_pages_count: int = 0
    warnings: list[str] = Field(default_factory=list)
