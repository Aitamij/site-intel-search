"""Специализированные обработчики форматов PDF, DOCX, ODT, RTF и DOC (ФТ-07, ФТ-08)."""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from abc import ABC, abstractmethod

from site_search_common.schemas import DocumentFormat

from .detector import TextLayerAnalyzer
from .models import (
    ExtractionError,
    ExtractionErrorCode,
    ExtractorConfig,
    PageText,
)
from .ocr import OcrEngine


def normalize_extracted_text(text: str) -> str:
    """Нормализует извлечённый текст: исправляет переносы слов, пробелы и пустые строки."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    # Склейка переносов слов через дефис на границе строки
    text = re.sub(r"([А-Яа-яЁёA-Za-z])-\n([А-Яа-яЁёA-Za-z])", r"\1\2", text)
    # Удаление множественных пробелов внутри строк
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    normalized = "\n".join(lines)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


class BaseDocumentExtractor(ABC):
    """Абстрактный базовый класс обработчика документов конкретного формата."""

    supported_format: DocumentFormat

    @abstractmethod
    def extract(
        self,
        data: bytes,
        config: ExtractorConfig,
    ) -> tuple[list[PageText], str | None, list[str]]:
        """Извлекает список страниц, опциональный заголовок из метаданных и список предупреждений."""


class PdfExtractor(BaseDocumentExtractor):
    """Обработчик PDF: постраничное извлечение текстового слоя и CPU OCR для сканов (ФТ-08)."""

    supported_format = DocumentFormat.PDF

    def __init__(
        self,
        ocr_engine: OcrEngine,
        text_layer_analyzer: TextLayerAnalyzer | None = None,
    ) -> None:
        self.ocr_engine = ocr_engine
        self.text_layer_analyzer = text_layer_analyzer

    def extract(
        self,
        data: bytes,
        config: ExtractorConfig,
    ) -> tuple[list[PageText], str | None, list[str]]:
        from pypdf import PdfReader

        analyzer = self.text_layer_analyzer or TextLayerAnalyzer(
            min_chars=config.min_text_layer_chars,
            min_readable_ratio=config.min_readable_ratio,
        )

        try:
            reader = PdfReader(io.BytesIO(data))
        except Exception as exc:
            raise ExtractionError(
                ExtractionErrorCode.CORRUPTED_FILE,
                f"Не удалось прочитать структуру PDF: {exc}",
            ) from exc

        if reader.is_encrypted:
            try:
                if not reader.decrypt(""):
                    raise ExtractionError(
                        ExtractionErrorCode.ENCRYPTED_FILE,
                        "PDF защищён паролем и недоступен для извлечения.",
                    )
            except ExtractionError:
                raise
            except Exception as exc:
                raise ExtractionError(
                    ExtractionErrorCode.ENCRYPTED_FILE,
                    f"Ошибка расшифровки PDF: {exc}",
                ) from exc

        title: str | None = None
        if reader.metadata and getattr(reader.metadata, "title", None):
            raw_title = str(reader.metadata.title).strip()
            if raw_title:
                title = raw_title

        total_pages = len(reader.pages)
        warnings: list[str] = []
        pages_to_process = min(total_pages, config.max_pdf_pages)
        if total_pages > config.max_pdf_pages:
            warnings.append(
                f"Документ содержит {total_pages} стр., обработаны первые {config.max_pdf_pages} стр."
            )

        pdfium_doc = None
        pages: list[PageText] = []
        try:
            for idx in range(pages_to_process):
                page_num = idx + 1
                raw_text = ""
                try:
                    raw_text = reader.pages[idx].extract_text() or ""
                except Exception as exc:
                    warnings.append(f"Стр. {page_num}: сбой чтения текстового слоя ({exc}).")

                metrics = analyzer.analyze(raw_text)
                if metrics.is_usable:
                    clean = normalize_extracted_text(raw_text)
                    if clean:
                        pages.append(PageText(page_number=page_num, text=clean, is_ocr=False))
                    continue

                # Страница без пригодного текстового слоя -> локальный CPU OCR
                if not config.ocr_enabled:
                    warnings.append(f"Стр. {page_num}: отсутствует текстовый слой, OCR отключён.")
                    continue
                if not self.ocr_engine.is_available():
                    warnings.append(
                        f"Стр. {page_num}: требуется OCR, но локальный движок недоступен."
                    )
                    continue

                if pdfium_doc is None:
                    import pypdfium2 as pdfium

                    pdfium_doc = pdfium.PdfDocument(data)

                scale = config.ocr_render_dpi / 72.0
                bitmap = pdfium_doc[idx].render(scale=scale)
                pil_image = bitmap.to_pil()
                ocr_text = normalize_extracted_text(
                    self.ocr_engine.recognize(pil_image, languages=config.ocr_languages)
                )
                if ocr_text:
                    pages.append(PageText(page_number=page_num, text=ocr_text, is_ocr=True))
                else:
                    warnings.append(f"Стр. {page_num}: OCR не обнаружил читаемого текста.")
        finally:
            if pdfium_doc is not None:
                pdfium_doc.close()

        return pages, title, warnings


class DocxExtractor(BaseDocumentExtractor):
    """Обработчик документов Microsoft Word OpenXML (.docx): абзацы и таблицы."""

    supported_format = DocumentFormat.DOCX

    def extract(
        self,
        data: bytes,
        config: ExtractorConfig,
    ) -> tuple[list[PageText], str | None, list[str]]:
        from docx import Document

        try:
            doc = Document(io.BytesIO(data))
        except Exception as exc:
            raise ExtractionError(
                ExtractionErrorCode.CORRUPTED_FILE,
                f"Не удалось открыть DOCX-файл: {exc}",
            ) from exc

        blocks: list[str] = []
        for para in doc.paragraphs:
            text = para.text.strip()
            if text:
                blocks.append(text)

        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                row_text = " | ".join(c for c in cells if c)
                if row_text:
                    blocks.append(row_text)

        title = (doc.core_properties.title or "").strip() or None
        full_text = normalize_extracted_text("\n\n".join(blocks))
        pages = [PageText(page_number=None, text=full_text, is_ocr=False)] if full_text else []
        return pages, title, []


class OdtExtractor(BaseDocumentExtractor):
    """Обработчик OpenDocument Text (.odt): разбор content.xml и meta.xml."""

    supported_format = DocumentFormat.ODT

    _TEXT_NS = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
    _DC_NS = "{http://purl.org/dc/elements/1.1/}"

    def extract(
        self,
        data: bytes,
        config: ExtractorConfig,
    ) -> tuple[list[PageText], str | None, list[str]]:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                if "content.xml" not in zf.namelist():
                    raise ExtractionError(
                        ExtractionErrorCode.CORRUPTED_FILE,
                        "В архиве ODT отсутствует content.xml.",
                    )
                content_xml = zf.read("content.xml")
                meta_xml = zf.read("meta.xml") if "meta.xml" in zf.namelist() else None
        except ExtractionError:
            raise
        except Exception as exc:
            raise ExtractionError(
                ExtractionErrorCode.CORRUPTED_FILE,
                f"Ошибка чтения ODT-архива: {exc}",
            ) from exc

        title: str | None = None
        if meta_xml:
            try:
                meta_root = ET.fromstring(meta_xml)
                title_elem = meta_root.find(f".//{self._DC_NS}title")
                if title_elem is not None and title_elem.text:
                    title = title_elem.text.strip() or None
            except ET.ParseError:
                pass

        try:
            root = ET.fromstring(content_xml)
        except ET.ParseError as exc:
            raise ExtractionError(
                ExtractionErrorCode.CORRUPTED_FILE,
                f"Некорректный XML в ODT: {exc}",
            ) from exc

        blocks: list[str] = []
        for elem in root.iter():
            if elem.tag in (f"{self._TEXT_NS}h", f"{self._TEXT_NS}p"):
                text = "".join(elem.itertext()).strip()
                if text:
                    blocks.append(text)

        full_text = normalize_extracted_text("\n\n".join(blocks))
        pages = [PageText(page_number=None, text=full_text, is_ocr=False)] if full_text else []
        return pages, title, []


class RtfExtractor(BaseDocumentExtractor):
    """Обработчик Rich Text Format (.rtf) с поддержкой кириллицы (cp1251 / Unicode)."""

    supported_format = DocumentFormat.RTF

    def extract(
        self,
        data: bytes,
        config: ExtractorConfig,
    ) -> tuple[list[PageText], str | None, list[str]]:
        from striprtf.striprtf import rtf_to_text

        try:
            # RTF-разметка использует ASCII-управляющие последовательности, а 8-битные символы чаще в cp1251
            raw_rtf = data.decode("cp1251", errors="ignore")
            extracted = rtf_to_text(raw_rtf, encoding="cp1251", errors="ignore")
        except Exception as exc:
            raise ExtractionError(
                ExtractionErrorCode.CORRUPTED_FILE,
                f"Ошибка разбора RTF-документа: {exc}",
            ) from exc

        full_text = normalize_extracted_text(extracted)
        pages = [PageText(page_number=None, text=full_text, is_ocr=False)] if full_text else []
        return pages, None, []


class DocExtractor(BaseDocumentExtractor):
    """Обработчик устаревшего бинарного формата Microsoft Word (.doc) через локальный LibreOffice/antiword."""

    supported_format = DocumentFormat.DOC

    def __init__(
        self,
        soffice_cmd: str | None = None,
        antiword_cmd: str | None = None,
        docx_extractor: DocxExtractor | None = None,
    ) -> None:
        self.soffice_cmd = soffice_cmd or shutil.which("soffice") or shutil.which("libreoffice")
        self.antiword_cmd = antiword_cmd or shutil.which("antiword")
        self.docx_extractor = docx_extractor or DocxExtractor()

    def extract(
        self,
        data: bytes,
        config: ExtractorConfig,
    ) -> tuple[list[PageText], str | None, list[str]]:
        with tempfile.TemporaryDirectory(prefix="doc_extract_") as tmp_dir:
            src_path = os.path.join(tmp_dir, "input.doc")
            with open(src_path, "wb") as fh:
                fh.write(data)

            # Вариант 1: локальная конвертация .doc -> .docx через LibreOffice headless
            if self.soffice_cmd:
                try:
                    proc = subprocess.run(
                        [
                            self.soffice_cmd,
                            "--headless",
                            "--convert-to",
                            "docx",
                            "--outdir",
                            tmp_dir,
                            src_path,
                        ],
                        capture_output=True,
                        timeout=max(5, int(config.timeout_seconds)),
                        check=False,
                    )
                    converted = os.path.join(tmp_dir, "input.docx")
                    if proc.returncode == 0 and os.path.exists(converted):
                        with open(converted, "rb") as fh:
                            return self.docx_extractor.extract(fh.read(), config)
                except subprocess.TimeoutExpired as exc:
                    raise ExtractionError(
                        ExtractionErrorCode.TIMEOUT,
                        "Превышен лимит времени конвертации DOC через LibreOffice.",
                    ) from exc

            # Вариант 2: утилита antiword
            if self.antiword_cmd:
                try:
                    proc = subprocess.run(
                        [self.antiword_cmd, "-m", "UTF-8.txt", src_path],
                        capture_output=True,
                        timeout=max(5, int(config.timeout_seconds)),
                        check=False,
                    )
                    if proc.returncode == 0:
                        text = normalize_extracted_text(
                            proc.stdout.decode("utf-8", errors="ignore")
                        )
                        pages = (
                            [PageText(page_number=None, text=text, is_ocr=False)]
                            if text
                            else []
                        )
                        return pages, None, []
                except subprocess.TimeoutExpired as exc:
                    raise ExtractionError(
                        ExtractionErrorCode.TIMEOUT,
                        "Превышен лимит времени разбора DOC через antiword.",
                    ) from exc

            # Вариант 3: извлечение читаемых текстовых потоков UTF-16LE/cp1251 при отсутствии внешних утилит
            fallback_text = self._extract_readable_fallback(data)
            if fallback_text:
                return (
                    [PageText(page_number=None, text=fallback_text, is_ocr=False)],
                    None,
                    [
                        "Локальный конвертер LibreOffice/antiword недоступен; применено базовое извлечение строк."
                    ],
                )

            raise ExtractionError(
                ExtractionErrorCode.CONVERTER_UNAVAILABLE,
                "Для обработки бинарного формата .doc требуется локальный LibreOffice (soffice) или antiword.",
            )

    @staticmethod
    def _extract_readable_fallback(data: bytes) -> str:
        # Иногда .doc на госсайтах оказывается переименованным RTF или UTF-8/UTF-16 текстом
        if data.lstrip().startswith(b"{\\rtf"):
            from striprtf.striprtf import rtf_to_text

            return normalize_extracted_text(
                rtf_to_text(data.decode("cp1251", errors="ignore"), encoding="cp1251", errors="ignore")
            )
        # Поиск длинных осмысленных кириллических последовательностей UTF-16LE
        decoded = data.decode("utf-16-le", errors="ignore")
        matches = re.findall(r"[А-Яа-яЁё0-9][А-Яа-яЁёA-Za-z0-9 ,.;:«»\"'()№\-]{20,}", decoded)
        return normalize_extracted_text("\n".join(matches))
