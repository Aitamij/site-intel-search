"""Детектор форматов документов и анализатор качества текстового слоя PDF (ФТ-07, ФТ-08)."""

from __future__ import annotations

import io
import os
import re
import zipfile
from dataclasses import dataclass
from urllib.parse import urlparse

from site_search_common.schemas import DocumentFormat


_EXTENSION_MAP: dict[str, DocumentFormat] = {
    ".pdf": DocumentFormat.PDF,
    ".doc": DocumentFormat.DOC,
    ".docx": DocumentFormat.DOCX,
    ".odt": DocumentFormat.ODT,
    ".rtf": DocumentFormat.RTF,
}

_MIME_MAP: dict[str, DocumentFormat] = {
    "application/pdf": DocumentFormat.PDF,
    "application/msword": DocumentFormat.DOC,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": DocumentFormat.DOCX,
    "application/vnd.oasis.opendocument.text": DocumentFormat.ODT,
    "application/rtf": DocumentFormat.RTF,
    "text/rtf": DocumentFormat.RTF,
}


class FormatDetector:
    """Определяет формат документа по сигнатуре байтов (magic bytes), MIME-типу и расширению URL."""

    @staticmethod
    def detect(
        data: bytes,
        *,
        url: str = "",
        content_type: str | None = None,
    ) -> DocumentFormat | None:
        """Возвращает распознанный DocumentFormat или None для неподдерживаемого файла."""
        head = data[:32]

        # 1. Сигнатуры файлов (наивысший приоритет)
        if head.startswith(b"%PDF-"):
            return DocumentFormat.PDF
        if head.lstrip().startswith(b"{\\rtf"):
            return DocumentFormat.RTF
        if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            return DocumentFormat.DOC
        if head.startswith(b"PK\x03\x04"):
            zip_fmt = FormatDetector._detect_zip_office_format(data)
            if zip_fmt is not None:
                return zip_fmt

        # 2. MIME-заголовок Content-Type
        if content_type:
            mime = content_type.split(";")[0].strip().lower()
            if mime in _MIME_MAP:
                return _MIME_MAP[mime]

        # 3. Расширение в URL
        if url:
            path = urlparse(url).path.lower()
            _, ext = os.path.splitext(path)
            if ext in _EXTENSION_MAP:
                return _EXTENSION_MAP[ext]

        return None

    @staticmethod
    def _detect_zip_office_format(data: bytes) -> DocumentFormat | None:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
                if "word/document.xml" in names:
                    return DocumentFormat.DOCX
                if "mimetype" in names:
                    mime_bytes = zf.read("mimetype").decode("utf-8", errors="ignore").strip()
                    if mime_bytes == "application/vnd.oasis.opendocument.text":
                        return DocumentFormat.ODT
                if "content.xml" in names and "styles.xml" in names:
                    return DocumentFormat.ODT
        except zipfile.BadZipFile:
            return None
        return None


@dataclass(frozen=True)
class TextLayerMetrics:
    """Метрики пригодности текстового слоя страницы PDF."""

    non_whitespace_chars: int
    readable_ratio: float
    replacement_ratio: float
    is_usable: bool


class TextLayerAnalyzer:
    """Определяет, содержит ли страница PDF пригодный текстовый слой или требует OCR (ФТ-08)."""

    _READABLE_RE = re.compile(r"[А-Яа-яЁёA-Za-z0-9.,;:!?«»\"'()№%—\-/]")

    def __init__(
        self,
        min_chars: int = 40,
        min_readable_ratio: float = 0.55,
        max_replacement_ratio: float = 0.15,
    ) -> None:
        self.min_chars = min_chars
        self.min_readable_ratio = min_readable_ratio
        self.max_replacement_ratio = max_replacement_ratio

    def analyze(self, raw_text: str) -> TextLayerMetrics:
        """Оценивает извлечённый текстовый слой страницы и возвращает решение о необходимости OCR."""
        compact = "".join(raw_text.split())
        total = len(compact)
        if total == 0:
            return TextLayerMetrics(
                non_whitespace_chars=0,
                readable_ratio=0.0,
                replacement_ratio=0.0,
                is_usable=False,
            )

        readable_count = len(self._READABLE_RE.findall(compact))
        replacement_count = compact.count("\ufffd") + sum(
            1 for ch in compact if ord(ch) < 32
        )
        readable_ratio = readable_count / total
        replacement_ratio = replacement_count / total

        is_usable = (
            total >= self.min_chars
            and readable_ratio >= self.min_readable_ratio
            and replacement_ratio <= self.max_replacement_ratio
        )
        return TextLayerMetrics(
            non_whitespace_chars=total,
            readable_ratio=round(readable_ratio, 4),
            replacement_ratio=round(replacement_ratio, 4),
            is_usable=is_usable,
        )
