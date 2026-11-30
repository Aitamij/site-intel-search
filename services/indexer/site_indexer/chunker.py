"""Разбиение текста на смысловые фрагменты (чанки) с сохранением метаданных источников (ФТ-09)."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from doc_extractor.models import ExtractedDocument, PageText
from site_search_common.schemas import ChunkRecord, DocumentFormat
from site_search_common.url_utils import UrlNormalizer


class SemanticTextChunker:
    """Разбивает текст по границам абзацев и заголовков на фрагменты (~2000 символов) с перекрытием."""

    _SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")

    def __init__(
        self,
        target_chars: int = 2000,
        overlap_chars: int = 200,
        min_chunk_chars: int = 80,
    ) -> None:
        if overlap_chars >= target_chars:
            raise ValueError("overlap_chars должен быть меньше target_chars")
        self.target_chars = target_chars
        self.overlap_chars = overlap_chars
        self.min_chunk_chars = min_chunk_chars

    def chunk_text_blocks(self, text: str) -> list[str]:
        """Делит единый блок текста по абзацам/предложениям на фрагменты с перекрытием."""
        cleaned = text.strip()
        if not cleaned:
            return []
        if len(cleaned) <= self.target_chars:
            return [cleaned]

        # Первичное разбиение по абзацам и заголовкам
        raw_paragraphs = [p.strip() for p in re.split(r"\n{2,}", cleaned) if p.strip()]
        units: list[str] = []
        for para in raw_paragraphs:
            if len(para) <= self.target_chars:
                units.append(para)
            else:
                units.extend(self._split_long_paragraph(para))

        chunks: list[str] = []
        current_parts: list[str] = []
        current_len = 0

        for unit in units:
            sep_len = 2 if current_parts else 0
            if current_parts and current_len + sep_len + len(unit) > self.target_chars:
                chunk_text = "\n\n".join(current_parts).strip()
                if chunk_text:
                    chunks.append(chunk_text)
                overlap_tail = self._build_overlap(chunk_text)
                current_parts = [overlap_tail, unit] if overlap_tail else [unit]
                current_len = sum(len(p) for p in current_parts) + (2 if overlap_tail else 0)
            else:
                current_parts.append(unit)
                current_len += sep_len + len(unit)

        if current_parts:
            tail = "\n\n".join(current_parts).strip()
            if tail:
                if chunks and len(tail) < self.min_chunk_chars and len(chunks[-1]) + len(tail) <= int(self.target_chars * 1.25):
                    chunks[-1] = f"{chunks[-1]}\n\n{tail}"
                else:
                    chunks.append(tail)

        return chunks

    def _split_long_paragraph(self, paragraph: str) -> list[str]:
        sentences = [s.strip() for s in self._SENTENCE_SPLIT_RE.split(paragraph) if s.strip()]
        result: list[str] = []
        buf = ""
        for sent in sentences:
            if len(sent) > self.target_chars:
                if buf:
                    result.append(buf)
                    buf = ""
                for start in range(0, len(sent), self.target_chars - self.overlap_chars):
                    piece = sent[start : start + self.target_chars].strip()
                    if piece:
                        result.append(piece)
                continue
            candidate = f"{buf} {sent}".strip() if buf else sent
            if len(candidate) <= self.target_chars:
                buf = candidate
            else:
                if buf:
                    result.append(buf)
                buf = sent
        if buf:
            result.append(buf)
        return result

    def _build_overlap(self, previous_chunk: str) -> str:
        if self.overlap_chars <= 0 or not previous_chunk:
            return ""
        tail = previous_chunk[-self.overlap_chars :]
        # Сдвигаем к ближайшей границе слова, чтобы не обрывать слово посередине
        first_space = tail.find(" ")
        if 0 < first_space < len(tail) // 2:
            tail = tail[first_space + 1 :]
        return tail.strip()

    def chunk_html_page(
        self,
        *,
        site_id: str,
        url: str,
        title: str,
        text: str,
        content_hash: str | None = None,
    ) -> list[ChunkRecord]:
        """Формирует список ChunkRecord для очищенной HTML-страницы."""
        source_id = UrlNormalizer.compute_source_id(url)
        digest = content_hash or hashlib.sha256(text.encode("utf-8")).hexdigest()
        now_iso = datetime.now(timezone.utc).isoformat()

        raw_chunks = self.chunk_text_blocks(text)
        return [
            ChunkRecord(
                chunk_id=f"{source_id}_p0_c{idx}",
                site_id=site_id,
                source_id=source_id,
                url=url,
                title=title,
                source_format=DocumentFormat.HTML,
                page_number=None,
                chunk_index=idx,
                text=chunk_text,
                content_hash=digest,
                parent_url=None,
                is_ocr=False,
                indexed_at=now_iso,
            )
            for idx, chunk_text in enumerate(raw_chunks)
        ]

    def chunk_extracted_document(
        self,
        *,
        site_id: str,
        document: ExtractedDocument,
    ) -> list[ChunkRecord]:
        """Формирует список ChunkRecord для документа (PDF/DOC/DOCX/ODT/RTF) с сохранением номеров страниц."""
        source_id = UrlNormalizer.compute_source_id(document.source_url)
        now_iso = datetime.now(timezone.utc).isoformat()
        records: list[ChunkRecord] = []
        global_chunk_idx = 0

        pages: list[PageText] = document.pages
        for page in pages:
            page_chunks = self.chunk_text_blocks(page.text)
            page_tag = page.page_number if page.page_number is not None else 0
            for chunk_text in page_chunks:
                records.append(
                    ChunkRecord(
                        chunk_id=f"{source_id}_p{page_tag}_c{global_chunk_idx}",
                        site_id=site_id,
                        source_id=source_id,
                        url=document.source_url,
                        title=document.title,
                        source_format=document.source_format,
                        page_number=page.page_number,
                        chunk_index=global_chunk_idx,
                        text=chunk_text,
                        content_hash=document.content_hash,
                        parent_url=document.parent_url,
                        is_ocr=page.is_ocr,
                        indexed_at=now_iso,
                    )
                )
                global_chunk_idx += 1

        return records
