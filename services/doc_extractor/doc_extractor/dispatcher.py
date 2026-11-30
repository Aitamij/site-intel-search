"""Диспетчер подсистемы извлечения текста из документов (ФТ-07, ФТ-08, НТ-03)."""

from __future__ import annotations

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from urllib.parse import unquote, urlparse

from site_search_common.schemas import DocumentFormat

from .detector import FormatDetector
from .extractors import (
    BaseDocumentExtractor,
    DocExtractor,
    DocxExtractor,
    OdtExtractor,
    PdfExtractor,
    RtfExtractor,
)
from .models import (
    ExtractedDocument,
    ExtractionError,
    ExtractionErrorCode,
    ExtractorConfig,
)
from .ocr import OcrEngine, TesseractOcrEngine


class DocumentExtractionDispatcher:
    """Единая точка входа для извлечения текста из вложений с контролем размера, формата и таймаута."""

    def __init__(
        self,
        config: ExtractorConfig | None = None,
        ocr_engine: OcrEngine | None = None,
        extractors: dict[DocumentFormat, BaseDocumentExtractor] | None = None,
    ) -> None:
        self.config = config or ExtractorConfig()
        self.ocr_engine = ocr_engine or TesseractOcrEngine()
        self.extractors: dict[DocumentFormat, BaseDocumentExtractor] = extractors or {
            DocumentFormat.PDF: PdfExtractor(ocr_engine=self.ocr_engine),
            DocumentFormat.DOCX: DocxExtractor(),
            DocumentFormat.ODT: OdtExtractor(),
            DocumentFormat.RTF: RtfExtractor(),
            DocumentFormat.DOC: DocExtractor(),
        }

    def extract_bytes(
        self,
        data: bytes,
        *,
        source_url: str,
        parent_url: str | None = None,
        content_type: str | None = None,
        fallback_title: str | None = None,
        max_file_size_bytes: int | None = None,
    ) -> ExtractedDocument:
        """Проверяет ограничения, выбирает обработчик формата и возвращает унифицированный документ."""
        size_limit = max_file_size_bytes or self.config.max_file_size_bytes
        if len(data) > size_limit:
            raise ExtractionError(
                ExtractionErrorCode.FILE_TOO_LARGE,
                f"Размер файла ({len(data)} байт) превышает лимит ({size_limit} байт).",
            )

        fmt = FormatDetector.detect(data, url=source_url, content_type=content_type)
        if fmt is None or fmt not in self.extractors:
            raise ExtractionError(
                ExtractionErrorCode.UNSUPPORTED_FORMAT,
                f"Неподдерживаемый формат файла для {source_url} (Content-Type: {content_type}).",
            )

        extractor = self.extractors[fmt]
        pool = ThreadPoolExecutor(max_workers=1)
        future = pool.submit(extractor.extract, data, self.config)
        try:
            pages, meta_title, warnings = future.result(timeout=self.config.timeout_seconds)
        except FuturesTimeoutError as exc:
            future.cancel()
            pool.shutdown(wait=False, cancel_futures=True)
            raise ExtractionError(
                ExtractionErrorCode.TIMEOUT,
                f"Превышен таймаут извлечения ({self.config.timeout_seconds} с) для {source_url}.",
            ) from exc
        except ExtractionError:
            pool.shutdown(wait=False)
            raise
        except Exception as exc:
            pool.shutdown(wait=False)
            raise ExtractionError(
                ExtractionErrorCode.INTERNAL_ERROR,
                f"Внутренняя ошибка извлечения {source_url}: {exc}",
            ) from exc
        else:
            pool.shutdown(wait=False)

        non_empty_pages = [p for p in pages if p.text.strip()]
        if not non_empty_pages:
            raise ExtractionError(
                ExtractionErrorCode.EMPTY_CONTENT,
                f"Не удалось извлечь текстовое содержимое из документа {source_url}.",
            )

        combined_text = "\n\n".join(p.text for p in non_empty_pages)
        content_hash = hashlib.sha256(combined_text.encode("utf-8")).hexdigest()
        title = self._choose_title(meta_title, fallback_title, source_url)

        return ExtractedDocument(
            source_url=source_url,
            parent_url=parent_url,
            title=title,
            source_format=fmt,
            pages=non_empty_pages,
            content_hash=content_hash,
            total_chars=len(combined_text),
            ocr_pages_count=sum(1 for p in non_empty_pages if p.is_ocr),
            warnings=warnings,
        )

    _GENERIC_TITLES = frozenset(
        {
            "закон",
            "приложение",
            "приложение 1",
            "приложение № 1",
            "документ",
            "скачать",
            "скачать документ",
            "untitled",
            "microsoft word",
        }
    )

    @classmethod
    def _choose_title(
        cls,
        meta_title: str | None,
        fallback_title: str | None,
        source_url: str,
    ) -> str:
        """Выбирает наиболее информативный заголовок документа, отсекая обрывочные метаданные ('П', 'Закон', 'Приложение 1')."""
        url_title = cls._title_from_url(source_url)
        clean_meta = (meta_title or "").strip()
        clean_fallback = (fallback_title or "").strip()

        def _is_informative(candidate: str) -> bool:
            low = candidate.lower()
            if len(candidate) < 8 or low in cls._GENERIC_TITLES:
                return False
            if low.startswith("скачать") and len(candidate) < 35:
                return False
            return True

        if _is_informative(clean_meta):
            return clean_meta
        if _is_informative(clean_fallback):
            return clean_fallback
        return url_title or clean_meta or clean_fallback or source_url

    @staticmethod
    def _title_from_url(url: str) -> str:
        path = unquote(urlparse(url).path)
        filename = os.path.basename(path)
        stem, _ = os.path.splitext(filename)
        return stem.replace("_", " ").replace("-", " ").strip() or url
