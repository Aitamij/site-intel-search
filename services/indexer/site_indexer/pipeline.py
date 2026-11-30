"""Конвейер сбора, очистки, извлечения документов, чанкинга и индексации (ФТ-05..ФТ-11)."""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from collections import deque
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import urljoin
from urllib.robotparser import RobotFileParser

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from doc_extractor.dispatcher import DocumentExtractionDispatcher
from doc_extractor.models import ExtractionError
from site_search_common.models import CrawlJob, CrawlJobError, IndexedSource, Site
from site_search_common.opensearch_client import SearchIndexBackend
from site_search_common.schemas import DocumentFormat, JobStatus
from site_search_common.url_utils import HostValidator, UrlNormalizer

from .chunker import SemanticTextChunker
from .cleaner import ATTACHMENT_EXTENSIONS, HtmlContentCleaner
from .embed_client import EmbeddingClient
from .spider import CrawlBatchResult, CrawledResource

logger = logging.getLogger(__name__)


class HttpSiteCrawler:
    """Переиспользуемый HTTP-краулер (robots.txt, sitemap.xml, глубина, редиректы, вложения) для многократных фоновых запусков."""

    USER_AGENT = "SiteIntelSearchBot/0.2"

    def __init__(
        self,
        *,
        url_normalizer: UrlNormalizer | None = None,
        html_cleaner: HtmlContentCleaner | None = None,
        timeout_seconds: float = 20.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.normalizer = url_normalizer or UrlNormalizer()
        self.cleaner = html_cleaner or HtmlContentCleaner(url_normalizer=self.normalizer)
        self.timeout_seconds = timeout_seconds
        self._external_client = http_client

    def crawl(
        self,
        *,
        start_url: str,
        allowed_hosts: list[str],
        exclude_patterns: list[str] | None = None,
        respect_robots_txt: bool = True,
        use_sitemap: bool = True,
        max_depth: int = 3,
        max_pages: int = 1000,
        is_cancelled: Callable[[], bool] | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> CrawlBatchResult:
        """Выполняет обход сайта в ширину с учётом robots.txt, sitemap.xml, <base href> и границ домена."""
        result = CrawlBatchResult()
        validator = HostValidator(allowed_hosts, exclude_patterns)
        start_norm = self.normalizer.normalize(start_url)

        client = self._external_client or httpx.Client(
            timeout=self.timeout_seconds,
            follow_redirects=True,
            headers={"User-Agent": self.USER_AGENT},
        )
        should_close = self._external_client is None

        try:
            robots = self._load_robots(client, start_norm) if respect_robots_txt else None
            queue: deque[tuple[str, int]] = deque([(start_norm, 0)])
            enqueued: set[str] = {start_norm}
            visited: set[str] = set()
            attachments_seen: dict[str, tuple[str, str]] = {}  # att_url -> (parent_url, anchor_text)

            if use_sitemap:
                for loc in self._load_sitemap_urls(client, start_norm, validator):
                    if loc not in enqueued:
                        enqueued.add(loc)
                        queue.append((loc, 1))

            while queue and len(visited) < max_pages:
                if is_cancelled and is_cancelled():
                    return result

                current_url, depth = queue.popleft()
                if current_url in visited:
                    continue
                if not validator.is_crawlable(current_url):
                    continue
                if robots and not robots.can_fetch(self.USER_AGENT, current_url):
                    continue

                try:
                    resp = client.get(current_url)
                except Exception as exc:
                    result.errors.append((current_url, "download_error", str(exc)))
                    continue

                try:
                    final_url = self.normalizer.normalize(str(resp.url))
                except ValueError:
                    continue

                # Проверка переадресации по разрешённым адресам (ФТ-05)
                if not validator.is_crawlable(final_url):
                    continue

                if resp.status_code in (404, 410):
                    result.confirmed_deleted_urls.add(final_url)
                    continue
                if resp.status_code >= 400:
                    result.errors.append(
                        (final_url, f"http_{resp.status_code}", f"HTTP {resp.status_code}")
                    )
                    continue

                if final_url in visited:
                    continue
                visited.add(final_url)

                ctype = resp.headers.get("content-type", "")
                if self._looks_like_attachment(final_url, ctype):
                    result.attachments.append(
                        CrawledResource(
                            url=final_url,
                            status_code=resp.status_code,
                            content_type=ctype,
                            body=resp.content,
                            is_attachment=True,
                        )
                    )
                    continue

                if "html" not in ctype.lower() and not final_url.endswith(("/", ".html", ".htm")):
                    continue

                result.pages.append(
                    CrawledResource(
                        url=final_url,
                        status_code=resp.status_code,
                        content_type=ctype,
                        body=resp.content,
                        is_attachment=False,
                    )
                )

                cleaned = self.cleaner.clean(resp.text, final_url)
                for att in cleaned.attachment_links:
                    if validator.is_crawlable(att.url) and att.url not in attachments_seen:
                        if not robots or robots.can_fetch(self.USER_AGENT, att.url):
                            attachments_seen[att.url] = (final_url, att.anchor_text)

                if depth < max_depth:
                    for link in cleaned.page_links:
                        if (
                            validator.is_crawlable(link.url)
                            and link.url not in enqueued
                            and link.url not in visited
                        ):
                            enqueued.add(link.url)
                            queue.append((link.url, depth + 1))

                if progress_callback and len(result.pages) % 5 == 0:
                    progress_callback(len(result.pages), len(attachments_seen))

            if progress_callback:
                progress_callback(len(result.pages), len(attachments_seen))

            # Скачивание обнаруженных вложений
            for idx, (att_url, (parent_url, anchor_text)) in enumerate(attachments_seen.items(), start=1):
                if is_cancelled and is_cancelled():
                    return result
                try:
                    resp = client.get(att_url)
                except Exception as exc:
                    result.errors.append((att_url, "download_error", str(exc)))
                    continue

                try:
                    final_url = self.normalizer.normalize(str(resp.url))
                except ValueError:
                    continue
                if not validator.is_crawlable(final_url):
                    continue
                if resp.status_code in (404, 410):
                    result.confirmed_deleted_urls.add(final_url)
                    continue
                if resp.status_code >= 400:
                    result.errors.append(
                        (final_url, f"http_{resp.status_code}", f"HTTP {resp.status_code}")
                    )
                    continue

                result.attachments.append(
                    CrawledResource(
                        url=final_url,
                        status_code=resp.status_code,
                        content_type=resp.headers.get("content-type", ""),
                        body=resp.content,
                        is_attachment=True,
                        parent_url=parent_url,
                        anchor_text=anchor_text,
                    )
                )
                if progress_callback and idx % 5 == 0:
                    progress_callback(len(result.pages), len(attachments_seen))
        finally:
            if should_close:
                client.close()

        return result

    @staticmethod
    def _looks_like_attachment(url: str, content_type: str) -> bool:
        low_url = url.lower().split("?")[0]
        low_ct = content_type.lower()
        return any(low_url.endswith(ext) for ext in ATTACHMENT_EXTENSIONS) or any(
            marker in low_ct
            for marker in ("application/pdf", "msword", "wordprocessingml", "opendocument", "rtf")
        )

    def _load_robots(self, client: httpx.Client, start_url: str) -> RobotFileParser | None:
        robots_url = urljoin(start_url, "/robots.txt")
        try:
            resp = client.get(robots_url)
            if resp.status_code == 200:
                parser = RobotFileParser()
                parser.parse(resp.text.splitlines())
                return parser
        except Exception:
            return None
        return None

    def _load_sitemap_urls(
        self, client: httpx.Client, start_url: str, validator: HostValidator
    ) -> list[str]:
        sitemap_url = urljoin(start_url, "/sitemap.xml")
        urls: list[str] = []
        try:
            resp = client.get(sitemap_url)
            if resp.status_code != 200:
                return []
            root = ET.fromstring(resp.content)
        except Exception:
            return []

        for elem in root.iter():
            if elem.tag.endswith("loc") and elem.text:
                try:
                    norm = self.normalizer.normalize(elem.text.strip())
                except ValueError:
                    continue
                if validator.is_crawlable(norm) and not norm.endswith(".xml"):
                    urls.append(norm)
        return urls


class SiteIndexingPipeline:
    """Координатор полного цикла индексации сайта: обход -> очистка/OCR -> чанкинг -> векторизация -> OpenSearch."""

    def __init__(
        self,
        *,
        search_backend: SearchIndexBackend,
        embedding_client: EmbeddingClient,
        doc_dispatcher: DocumentExtractionDispatcher | None = None,
        html_cleaner: HtmlContentCleaner | None = None,
        chunker: SemanticTextChunker | None = None,
        crawler: HttpSiteCrawler | None = None,
    ) -> None:
        self.search_backend = search_backend
        self.embedding_client = embedding_client
        self.doc_dispatcher = doc_dispatcher or DocumentExtractionDispatcher()
        self.html_cleaner = html_cleaner or HtmlContentCleaner()
        self.chunker = chunker or SemanticTextChunker()
        self.crawler = crawler or HttpSiteCrawler(html_cleaner=self.html_cleaner)

    def run_job(
        self,
        db: Session,
        site: Site,
        job: CrawlJob,
        *,
        crawl_result: CrawlBatchResult | None = None,
    ) -> CrawlJob:
        """Выполняет фоновое задание индексации, обновляя счётчики, индекс OpenSearch и журнал ошибок."""
        job_id = job.id
        site_id = site.id
        site_start_url = site.start_url
        site_index_name = site.index_name
        site_max_file_mb = site.max_file_size_mb

        now = datetime.now(timezone.utc)
        job.status = JobStatus.RUNNING.value
        job.started_at = now
        db.commit()

        def _is_job_stopped() -> bool:
            status_val = db.execute(
                select(CrawlJob.status).where(CrawlJob.id == job_id)
            ).scalar_one_or_none()
            return status_val is None or status_val == JobStatus.CANCELLED.value

        def _update_crawl_progress(pages_cnt: int, docs_cnt: int) -> None:
            if _is_job_stopped():
                return
            job.pages_crawled = pages_cnt
            job.documents_discovered = docs_cnt
            try:
                db.commit()
            except Exception:
                db.rollback()

        try:
            self.search_backend.ensure_index(site_index_name)

            batch = crawl_result or self.crawler.crawl(
                start_url=site.start_url,
                allowed_hosts=list(site.allowed_hosts),
                exclude_patterns=list(site.exclude_patterns),
                respect_robots_txt=site.respect_robots_txt,
                use_sitemap=site.use_sitemap,
                max_depth=site.max_depth,
                max_pages=site.max_pages,
                is_cancelled=_is_job_stopped,
                progress_callback=_update_crawl_progress,
            )

            if _is_job_stopped():
                logger.info("Задание %s отменено или сайт удалён — завершение без записи.", job_id)
                return job

            job.pages_crawled = 0
            job.documents_discovered = 0
            seen_source_ids: set[str] = set()

            # Фиксируем сетевые/HTTP-ошибки этапа обхода
            for err_url, err_code, err_msg in batch.errors:
                self._record_error(db, job, url=err_url, stage="crawl", code=err_code, message=err_msg)

            # 1. Обработка HTML-страниц
            for idx, page in enumerate(batch.pages, start=1):
                if idx % 10 == 0 and _is_job_stopped():
                    return job
                job.pages_crawled += 1
                try:
                    html_str = page.body.decode("utf-8", errors="replace")
                    cleaned = self.html_cleaner.clean(html_str, page.url)
                    if cleaned.is_listing:
                        job.pages_skipped_listing += 1
                        continue

                    source_id = UrlNormalizer.compute_source_id(cleaned.url)
                    seen_source_ids.add(source_id)

                    chunks = self.chunker.chunk_html_page(
                        site_id=site_id,
                        url=cleaned.url,
                        title=cleaned.title,
                        text=cleaned.text,
                        content_hash=cleaned.content_hash,
                    )
                    if not chunks:
                        continue

                    vectors = self.embedding_client.embed_texts(
                        [c.text for c in chunks], mode="passage"
                    )
                    for chunk, vec in zip(chunks, vectors):
                        chunk.embedding = vec

                    indexed_cnt = self.search_backend.replace_source_chunks(
                        site_index_name, source_id, chunks
                    )
                    self._upsert_indexed_source(
                        db,
                        site_id=site_id,
                        source_id=source_id,
                        url=cleaned.url,
                        title=cleaned.title,
                        source_format=DocumentFormat.HTML.value,
                        content_hash=cleaned.content_hash,
                        chunks_count=indexed_cnt,
                        job_id=job_id,
                    )
                    job.pages_indexed += 1
                    job.chunks_indexed += indexed_cnt
                except Exception as exc:
                    self._record_error(
                        db, job, url=page.url, stage="html_index", code="html_error", message=str(exc)
                    )
                if idx % 15 == 0:
                    db.commit()

            if _is_job_stopped():
                return job
            db.commit()

            # 2. Обработка вложений (PDF + OCR, DOC, DOCX, ODT, RTF)
            max_bytes = site_max_file_mb * 1024 * 1024
            for idx, att in enumerate(batch.attachments, start=1):
                if idx % 5 == 0 and _is_job_stopped():
                    return job
                job.documents_discovered += 1
                try:
                    extracted = self.doc_dispatcher.extract_bytes(
                        att.body,
                        source_url=att.url,
                        parent_url=att.parent_url,
                        content_type=att.content_type,
                        fallback_title=att.anchor_text,
                        max_file_size_bytes=max_bytes,
                    )
                    source_id = UrlNormalizer.compute_source_id(extracted.source_url)
                    seen_source_ids.add(source_id)

                    chunks = self.chunker.chunk_extracted_document(
                        site_id=site_id,
                        document=extracted,
                    )
                    if not chunks:
                        continue

                    vectors = self.embedding_client.embed_texts(
                        [c.text for c in chunks], mode="passage"
                    )
                    for chunk, vec in zip(chunks, vectors):
                        chunk.embedding = vec

                    indexed_cnt = self.search_backend.replace_source_chunks(
                        site_index_name, source_id, chunks
                    )
                    self._upsert_indexed_source(
                        db,
                        site_id=site_id,
                        source_id=source_id,
                        url=extracted.source_url,
                        title=extracted.title,
                        source_format=extracted.source_format.value,
                        content_hash=extracted.content_hash,
                        chunks_count=indexed_cnt,
                        job_id=job_id,
                    )
                    job.documents_indexed += 1
                    job.ocr_pages_processed += extracted.ocr_pages_count
                    job.chunks_indexed += indexed_cnt
                except ExtractionError as exc:
                    self._record_error(
                        db, job, url=att.url, stage="doc_extract", code=exc.code.value, message=exc.message
                    )
                except Exception as exc:
                    self._record_error(
                        db, job, url=att.url, stage="doc_index", code="doc_error", message=str(exc)
                    )
                if idx % 10 == 0:
                    db.commit()

            if _is_job_stopped():
                return job

            # 3. Подтверждённое удаление устаревших источников (ФТ-11)
            removed_count = self._prune_deleted_sources(
                db,
                site=site,
                seen_source_ids=seen_source_ids,
                confirmed_deleted_urls=batch.confirmed_deleted_urls,
            )
            job.sources_removed = removed_count

            job.status = (
                JobStatus.COMPLETED_WITH_ERRORS.value
                if job.errors_count > 0
                else JobStatus.COMPLETED.value
            )
            job.summary_message = (
                f"Проиндексировано страниц: {job.pages_indexed}, "
                f"документов: {job.documents_indexed} (OCR стр.: {job.ocr_pages_processed}), "
                f"фрагментов: {job.chunks_indexed}, ошибок: {job.errors_count}."
            )
            job.finished_at = datetime.now(timezone.utc)
            db.commit()
            return job
        except Exception as exc:
            logger.exception("Критическая ошибка задания индексации %s", job_id)
            db.rollback()
            fresh_job = db.get(CrawlJob, job_id)
            if fresh_job is not None and fresh_job.status != JobStatus.CANCELLED.value:
                fresh_job.status = JobStatus.FAILED.value
                fresh_job.summary_message = f"Критическая ошибка задания: {exc}"
                fresh_job.finished_at = datetime.now(timezone.utc)
                self._record_error(
                    db, fresh_job, url=site_start_url, stage="pipeline", code="fatal", message=str(exc)
                )
                db.commit()
                return fresh_job
            return job

    @staticmethod
    def _record_error(
        db: Session,
        job: CrawlJob,
        *,
        url: str,
        stage: str,
        code: str,
        message: str,
    ) -> None:
        db.add(
            CrawlJobError(
                job_id=job.id,
                url=url[:2048],
                stage=stage,
                error_code=code,
                message=message,
            )
        )
        job.errors_count += 1

    @staticmethod
    def _upsert_indexed_source(
        db: Session,
        *,
        site_id: str,
        source_id: str,
        url: str,
        title: str,
        source_format: str,
        content_hash: str,
        chunks_count: int,
        job_id: str,
    ) -> None:
        existing = (
            db.query(IndexedSource)
            .filter(IndexedSource.site_id == site_id, IndexedSource.source_id == source_id)
            .one_or_none()
        )
        now = datetime.now(timezone.utc)
        if existing:
            existing.url = url
            existing.title = title[:512]
            existing.source_format = source_format
            existing.content_hash = content_hash
            existing.chunks_count = chunks_count
            existing.last_job_id = job_id
            existing.missing_runs_count = 0
            existing.last_seen_at = now
        else:
            db.add(
                IndexedSource(
                    site_id=site_id,
                    source_id=source_id,
                    url=url,
                    title=title[:512],
                    source_format=source_format,
                    content_hash=content_hash,
                    chunks_count=chunks_count,
                    last_job_id=job_id,
                    missing_runs_count=0,
                    last_seen_at=now,
                )
            )

    def _prune_deleted_sources(
        self,
        db: Session,
        *,
        site: Site,
        seen_source_ids: set[str],
        confirmed_deleted_urls: set[str],
    ) -> int:
        """Удаляет фрагменты источников, подтвердивших 404/410 или отсутствующих 2 полных обхода подряд (ФТ-11)."""
        deleted_ids = {UrlNormalizer.compute_source_id(u) for u in confirmed_deleted_urls}
        existing_sources = (
            db.query(IndexedSource).filter(IndexedSource.site_id == site.id).all()
        )
        removed = 0
        for src in existing_sources:
            if src.source_id in seen_source_ids:
                src.missing_runs_count = 0
                continue
            if src.source_id in deleted_ids:
                self.search_backend.delete_source(site.index_name, src.source_id)
                db.delete(src)
                removed += 1
            else:
                src.missing_runs_count += 1
                if src.missing_runs_count >= 2:
                    self.search_backend.delete_source(site.index_name, src.source_id)
                    db.delete(src)
                    removed += 1
        return removed
