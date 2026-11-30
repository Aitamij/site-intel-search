"""Фоновый воркер подсистемы индексации: получение заданий из PostgreSQL и их выполнение (ФТ-03)."""

from __future__ import annotations

import logging
import time

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from site_search_common.config import AppSettings, get_settings
from site_search_common.db import create_engine_and_session, init_db
from site_search_common.models import CrawlJob, Site
from site_search_common.opensearch_client import SearchIndexBackend, create_search_backend
from site_search_common.schemas import JobStatus

from doc_extractor.dispatcher import DocumentExtractionDispatcher
from doc_extractor.models import ExtractorConfig

from .chunker import SemanticTextChunker
from .embed_client import EmbeddingClient, create_embedding_client
from .pipeline import SiteIndexingPipeline

logger = logging.getLogger(__name__)


class IndexingJobWorker:
    """Постоянный фоновый обработчик очереди заданий индексации в PostgreSQL."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        pipeline: SiteIndexingPipeline,
        poll_interval_seconds: float = 3.0,
    ) -> None:
        self.session_factory = session_factory
        self.pipeline = pipeline
        self.poll_interval_seconds = poll_interval_seconds
        self._stop_requested = False

    def claim_next_job(self, db: Session) -> tuple[Site, CrawlJob] | None:
        """Атомарно забирает следующее задание со статусом pending (SKIP LOCKED в PostgreSQL)."""
        stmt = (
            select(CrawlJob)
            .where(CrawlJob.status == JobStatus.PENDING.value)
            .order_by(CrawlJob.created_at.asc())
            .limit(1)
        )
        dialect_name = db.bind.dialect.name if db.bind is not None else ""
        if dialect_name == "postgresql":
            stmt = stmt.with_for_update(skip_locked=True)

        job = db.execute(stmt).scalar_one_or_none()
        if job is None:
            return None

        site = db.get(Site, job.site_id)
        if site is None:
            job.status = JobStatus.FAILED.value
            job.summary_message = "Сайт задания не найден в БД."
            db.commit()
            return None

        job.status = JobStatus.RUNNING.value
        db.commit()
        return site, job

    def process_one(self) -> CrawlJob | None:
        """Пытается получить и выполнить одно задание из очереди."""
        with self.session_factory() as db:
            claimed = self.claim_next_job(db)
            if claimed is None:
                return None
            site, job = claimed
            logger.info("Запуск задания %s для сайта %s (%s)", job.id, site.name, site.start_url)
            return self.pipeline.run_job(db, site, job)

    def run_forever(self) -> None:
        """Запускает бесконечный цикл опроса очереди заданий."""
        logger.info("Воркер индексации запущен (интервал опроса %.1f с)", self.poll_interval_seconds)
        while not self._stop_requested:
            try:
                processed = self.process_one()
                if processed is None:
                    time.sleep(self.poll_interval_seconds)
            except KeyboardInterrupt:
                break
            except Exception:
                logger.exception("Сбой в цикле воркера индексации")
                time.sleep(self.poll_interval_seconds)

    def stop(self) -> None:
        self._stop_requested = True


def build_worker_from_settings(settings: AppSettings | None = None) -> IndexingJobWorker:
    """Создаёт полностью настроенный экземпляр воркера из конфигурации окружения."""
    cfg = settings or get_settings()
    engine, session_factory = create_engine_and_session(cfg.database_url)
    init_db(engine)

    search_backend: SearchIndexBackend = create_search_backend(
        cfg.opensearch_url,
        username=cfg.opensearch_username,
        password=cfg.opensearch_password,
        verify_certs=cfg.opensearch_verify_certs,
        embedding_dim=cfg.embedding_dim,
    )
    embed_client: EmbeddingClient = create_embedding_client(
        cfg.embedder_url, embedding_dim=cfg.embedding_dim
    )
    doc_dispatcher = DocumentExtractionDispatcher(
        config=ExtractorConfig(
            max_file_size_bytes=cfg.doc_max_file_size_mb * 1024 * 1024,
            timeout_seconds=cfg.doc_extraction_timeout_sec,
            ocr_enabled=cfg.ocr_enabled,
            ocr_languages=cfg.ocr_languages,
        )
    )
    chunker = SemanticTextChunker(
        target_chars=cfg.chunk_target_chars,
        overlap_chars=cfg.chunk_overlap_chars,
    )
    pipeline = SiteIndexingPipeline(
        search_backend=search_backend,
        embedding_client=embed_client,
        doc_dispatcher=doc_dispatcher,
        chunker=chunker,
    )
    return IndexingJobWorker(session_factory=session_factory, pipeline=pipeline)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    worker = build_worker_from_settings()
    worker.run_forever()
