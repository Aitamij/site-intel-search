"""Серверная пост-фильтрация и проверка достоверности выдачи (ФТ-13, ФТ-16, НТ-06)."""

from __future__ import annotations

from site_search_common.schemas import DocumentFormat, SearchHit, SourceGroup
from site_search_common.url_utils import HostValidator, UrlNormalizer


class ResponsePostFilter:
    """Формирует итоговую выдачу строго из записей индекса сайта и проверяет разрешённые хосты."""

    def __init__(
        self,
        max_snippet_chars: int = 340,
        max_sources: int = 5,
        prefer_html_pages: bool = True,
        min_relative_score_ratio: float = 0.45,
        url_normalizer: UrlNormalizer | None = None,
    ) -> None:
        self.max_snippet_chars = max_snippet_chars
        self.max_sources = max_sources
        self.prefer_html_pages = prefer_html_pages
        self.min_relative_score_ratio = min_relative_score_ratio
        self.url_normalizer = url_normalizer or UrlNormalizer()

    def build_verified_sources(
        self,
        *,
        site_id: str,
        allowed_hosts: list[str],
        candidates: list[SearchHit],
        selected_chunk_ids: list[str],
    ) -> list[SourceGroup]:
        """Отбирает проверенные фрагменты индекса, очищает URL от параметров версии для слабовидящих/печати, проверяет домен и отдаёт приоритет веб-страницам."""
        validator = HostValidator(allowed_hosts)
        candidate_map: dict[str, SearchHit] = {c.chunk_id: c for c in candidates}

        verified_hits: list[tuple[SearchHit, str, str]] = []
        seen_chunk_ids: set[str] = set()

        for cid in selected_chunk_ids:
            if cid in seen_chunk_ids:
                continue
            hit = candidate_map.get(cid)
            if hit is None:
                # Игнорируем вымышленные или чужие chunk_id от LLM (ФТ-16, НТ-06)
                continue
            if hit.site_id != site_id:
                # Строгая изоляция по сайту (ФТ-13, НТ-02)
                continue
            try:
                canonical_url = self.url_normalizer.normalize(hit.url)
            except ValueError:
                continue
            if not validator.is_host_allowed(canonical_url):
                # Запрещаем любые ссылки вне разрешённых хостов сайта (ФТ-16)
                continue
            canonical_source_id = UrlNormalizer.compute_source_id(canonical_url)
            seen_chunk_ids.add(cid)
            verified_hits.append((hit, canonical_url, canonical_source_id))

        # Группировка всех проверенных фрагментов по каноническому URL источника (ФТ-13)
        grouped: dict[str, SourceGroup] = {}
        for hit, canonical_url, canonical_source_id in verified_hits:
            if canonical_source_id not in grouped:
                grouped[canonical_source_id] = SourceGroup(
                    source_id=hit.source_id,
                    title=hit.title,
                    url=canonical_url,
                    source_format=hit.source_format,
                    page_numbers=[hit.page_number] if hit.page_number is not None else [],
                    snippet=self._make_snippet(hit.text),
                    score=hit.rrf_score,
                    matched_chunk_ids=[hit.chunk_id],
                )
            else:
                grp = grouped[canonical_source_id]
                if hit.page_number is not None and hit.page_number not in grp.page_numbers:
                    grp.page_numbers.append(hit.page_number)
                    grp.page_numbers.sort()
                grp.matched_chunk_ids.append(hit.chunk_id)
                if hit.rrf_score > grp.score:
                    grp.score = hit.rrf_score
                    grp.snippet = self._make_snippet(hit.text)

        sources = list(grouped.values())
        if not sources:
            return []

        # Отсекаем заведомо слабый хвост относительно лучшего кандидата
        top_score = max(s.score for s in sources)
        if top_score > 0.0 and self.min_relative_score_ratio > 0.0:
            cutoff = top_score * self.min_relative_score_ratio
            filtered = [s for s in sources if s.score >= cutoff]
            if filtered:
                sources = filtered

        # Приоритет выдачи веб-страниц (HTML), затем вложенных документов (PDF/DOCX/DOC/ODT/RTF)
        if self.prefer_html_pages:
            sources.sort(
                key=lambda s: (0 if s.source_format == DocumentFormat.HTML else 1, -s.score)
            )
        else:
            sources.sort(key=lambda s: -s.score)

        return sources[: self.max_sources]

    def _make_snippet(self, text: str) -> str:
        compact = " ".join(text.split())
        if len(compact) <= self.max_snippet_chars:
            return compact
        cut = compact[: self.max_snippet_chars]
        last_space = cut.rfind(" ")
        if last_space > self.max_snippet_chars // 2:
            cut = cut[:last_space]
        return f"{cut}…"
