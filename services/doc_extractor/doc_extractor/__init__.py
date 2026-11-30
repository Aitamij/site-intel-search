"""Подсистема извлечения текста из документов (PDF + OCR, DOC, DOCX, ODT, RTF)."""

from .detector import FormatDetector, TextLayerAnalyzer, TextLayerMetrics
from .dispatcher import DocumentExtractionDispatcher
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
    PageText,
)
from .ocr import OcrEngine, TesseractOcrEngine, UnavailableOcrEngine

__all__ = [
    "BaseDocumentExtractor",
    "DocExtractor",
    "DocumentExtractionDispatcher",
    "DocxExtractor",
    "ExtractedDocument",
    "ExtractionError",
    "ExtractionErrorCode",
    "ExtractorConfig",
    "FormatDetector",
    "OcrEngine",
    "OdtExtractor",
    "PageText",
    "PdfExtractor",
    "RtfExtractor",
    "TesseractOcrEngine",
    "TextLayerAnalyzer",
    "TextLayerMetrics",
    "UnavailableOcrEngine",
]
