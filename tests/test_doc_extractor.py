"""Тесты подсистемы извлечения текста из документов (PDF + OCR, DOCX, ODT, RTF, DOC)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "demo-site"))

from generate_fixtures import (
    create_corrupted_pdf,
    create_docx,
    create_odt,
    create_rtf,
    create_scanned_pdf,
    create_text_pdf,
)

from doc_extractor import (
    DocumentExtractionDispatcher,
    ExtractionError,
    ExtractionErrorCode,
    ExtractorConfig,
    FormatDetector,
    TextLayerAnalyzer,
)
from site_search_common.schemas import DocumentFormat


class StubOcrEngine:
    """Тестовый CPU OCR-движок для детерминированной проверки ветки распознавания сканов."""

    def __init__(self, output_text: str) -> None:
        self.output_text = output_text
        self.calls: list[tuple[tuple[int, int], str]] = []

    def is_available(self) -> bool:
        return True

    def recognize(self, image: Image.Image, languages: str = "rus+eng") -> str:
        self.calls.append((image.size, languages))
        return self.output_text


def test_text_layer_analyzer_distinguishes_text_and_garbage():
    analyzer = TextLayerAnalyzer(min_chars=30, min_readable_ratio=0.55)
    good = analyzer.analyze("Приказ № 142-П о порядке предоставления мер социальной поддержки.")
    assert good.is_usable is True

    empty = analyzer.analyze("   \n\t  ")
    assert empty.is_usable is False

    corrupted_encoding = analyzer.analyze("\ufffd" * 80)
    assert corrupted_encoding.is_usable is False


def test_pdf_text_layer_extraction_preserves_pages(tmp_path: Path):
    pdf_path = tmp_path / "order_benefits.pdf"
    create_text_pdf(pdf_path)

    ocr = StubOcrEngine("НЕ ДОЛЖЕН ВЫЗЫВАТЬСЯ")
    dispatcher = DocumentExtractionDispatcher(ocr_engine=ocr)
    doc = dispatcher.extract_bytes(
        pdf_path.read_bytes(),
        source_url="https://example.gov.ru/docs/order_benefits.pdf",
        content_type="application/pdf",
    )

    assert doc.source_format == DocumentFormat.PDF
    assert len(doc.pages) == 2
    assert [p.page_number for p in doc.pages] == [1, 2]
    assert all(not p.is_ocr for p in doc.pages)
    assert doc.ocr_pages_count == 0
    assert len(ocr.calls) == 0
    assert "142-П" in doc.pages[0].text
    assert "СМЭВ" in doc.pages[1].text


def test_pdf_scan_triggers_cpu_ocr_rus_eng(tmp_path: Path):
    pdf_path = tmp_path / "scan_decree.pdf"
    create_scanned_pdf(pdf_path)

    ocr = StubOcrEngine("Постановление № 74-2026 Regional Digital Development Program 2026-2030")
    dispatcher = DocumentExtractionDispatcher(
        config=ExtractorConfig(ocr_enabled=True, ocr_languages="rus+eng"),
        ocr_engine=ocr,
    )
    doc = dispatcher.extract_bytes(
        pdf_path.read_bytes(),
        source_url="https://example.gov.ru/docs/scan_decree.pdf",
    )

    assert doc.source_format == DocumentFormat.PDF
    assert len(doc.pages) == 1
    assert doc.pages[0].page_number == 1
    assert doc.pages[0].is_ocr is True
    assert doc.ocr_pages_count == 1
    assert len(ocr.calls) == 1
    assert ocr.calls[0][1] == "rus+eng"
    assert "74-2026" in doc.pages[0].text


def test_docx_odt_rtf_extractors(tmp_path: Path):
    dispatcher = DocumentExtractionDispatcher()

    docx_path = tmp_path / "regulation.docx"
    create_docx(docx_path)
    docx_doc = dispatcher.extract_bytes(
        docx_path.read_bytes(),
        source_url="https://example.gov.ru/docs/regulation.docx",
    )
    assert docx_doc.source_format == DocumentFormat.DOCX
    assert "МФЦ" in docx_doc.pages[0].text
    assert "1 рабочий день" in docx_doc.pages[0].text  # Извлечено из таблицы
    assert "Регламент" in docx_doc.title

    odt_path = tmp_path / "memo.odt"
    create_odt(odt_path)
    odt_doc = dispatcher.extract_bytes(
        odt_path.read_bytes(),
        source_url="https://example.gov.ru/docs/memo.odt",
    )
    assert odt_doc.source_format == DocumentFormat.ODT
    assert "противодействию коррупции" in odt_doc.pages[0].text.lower()
    assert "Памятка" in odt_doc.title

    rtf_path = tmp_path / "schedule.rtf"
    create_rtf(rtf_path)
    rtf_doc = dispatcher.extract_bytes(
        rtf_path.read_bytes(),
        source_url="https://example.gov.ru/docs/schedule.rtf",
    )
    assert rtf_doc.source_format == DocumentFormat.RTF
    assert "Личный прием граждан" in rtf_doc.pages[0].text


def test_limits_and_error_handling(tmp_path: Path):
    dispatcher = DocumentExtractionDispatcher(
        config=ExtractorConfig(max_file_size_bytes=2048)
    )

    # Превышение лимита размера (НТ-03)
    with pytest.raises(ExtractionError) as exc_large:
        dispatcher.extract_bytes(
            b"%PDF-1.7" + b"0" * 3000,
            source_url="https://example.gov.ru/docs/huge.pdf",
        )
    assert exc_large.value.code == ExtractionErrorCode.FILE_TOO_LARGE

    # Повреждённый PDF
    broken_path = tmp_path / "broken.pdf"
    create_corrupted_pdf(broken_path)
    with pytest.raises(ExtractionError) as exc_broken:
        dispatcher.extract_bytes(
            broken_path.read_bytes(),
            source_url="https://example.gov.ru/docs/broken.pdf",
        )
    assert exc_broken.value.code == ExtractionErrorCode.CORRUPTED_FILE

    # Неподдерживаемый формат
    assert FormatDetector.detect(b"PNG_BINARY", url="https://example.gov.ru/img.png") is None
    with pytest.raises(ExtractionError) as exc_unsup:
        dispatcher.extract_bytes(
            b"PNG_BINARY",
            source_url="https://example.gov.ru/img.png",
            content_type="image/png",
        )
    assert exc_unsup.value.code == ExtractionErrorCode.UNSUPPORTED_FORMAT
