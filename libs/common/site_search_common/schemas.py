"""Общие перечисления и DTO-схемы данных комплекса."""

from __future__ import annotations

from enum import StrEnum
from typing import Optional
from pydantic import BaseModel, Field


class DocumentFormat(StrEnum):
    """Поддерживаемые форматы индексируемых источников (ФТ-06, ФТ-07)."""

    HTML = "html"
    PDF = "pdf"
    DOC = "doc"
    DOCX = "docx"
    ODT = "odt"
    RTF = "rtf"


class UserRole(StrEnum):
    """Роли пользователей административной панели (вышестоящая организация / оператор сайта)."""

    ADMIN = "admin"
    USER = "user"


class JobStatus(StrEnum):
    """Жизненный цикл фонового задания индексации (ФТ-03, ФТ-04)."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobTriggerType(StrEnum):
    """Тип запуска задания индексации."""

    INITIAL = "initial"
    REINDEX = "reindex"


class ChunkRecord(BaseModel):
    """Единица индексации (фрагмент документа/страницы), хранимая в OpenSearch (ФТ-09, ФТ-10)."""

    chunk_id: str = Field(..., description="Уникальный идентификатор фрагмента в индексе")
    site_id: str = Field(..., description="Идентификатор обслуживаемого сайта")
    source_id: str = Field(..., description="Идентификатор источника (SHA-256 от нормализованного URL)")
    url: str = Field(..., description="Нормализованный URL первоисточника")
    title: str = Field(..., description="Заголовок страницы или документа")
    source_format: DocumentFormat = Field(..., description="Формат источника (html/pdf/doc/docx/odt/rtf)")
    page_number: Optional[int] = Field(default=None, description="Номер страницы для PDF-документов")
    chunk_index: int = Field(default=0, ge=0, description="Порядковый номер фрагмента внутри источника")
    text: str = Field(..., description="Очищенный текст фрагмента (~2000 символов)")
    embedding: list[float] = Field(default_factory=list, description="Векторное представление текста")
    content_hash: str = Field(default="", description="SHA-256 хэш текста первоисточника")
    parent_url: Optional[str] = Field(default=None, description="URL HTML-страницы, ссылающейся на вложение")
    is_ocr: bool = Field(default=False, description="Признак извлечения текста через OCR")
    indexed_at: Optional[str] = Field(default=None, description="Время индексации в ISO-8601")


class SearchHit(BaseModel):
    """Кандидат, возвращённый гибридным поиском OpenSearch (BM25 + k-NN + RRF)."""

    chunk_id: str
    site_id: str
    source_id: str
    url: str
    title: str
    source_format: DocumentFormat
    page_number: Optional[int] = None
    chunk_index: int = 0
    text: str
    bm25_score: float = 0.0
    vector_score: float = 0.0
    rrf_score: float = 0.0
    parent_url: Optional[str] = None


class SourceGroup(BaseModel):
    """Сгруппированный первоисточник для безопасной выдачи пользователю (ФТ-13, ФТ-16)."""

    source_id: str
    title: str
    url: str
    source_format: DocumentFormat
    page_numbers: list[int] = Field(default_factory=list)
    snippet: str
    score: float
    matched_chunk_ids: list[str] = Field(default_factory=list)
