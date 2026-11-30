"""Административный контроллер управления заданиями индексации (ФТ-03, ФТ-04, НТ-04)."""

from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from site_search_common.models import AdminUser, CrawlJob, Site

from ..api_schemas import CrawlJobErrorResponse, CrawlJobResponse, JobCreateRequest
from ..repositories import JobRepository, SiteRepository
from ..security import ensure_site_access, get_current_admin, get_db_session

router = APIRouter(prefix="/api/v1/admin", tags=["admin-jobs"])


def _run_job_in_background_thread(app, site_id: str, job_id: str) -> None:
    """Выполняет фоновое задание индексации в отдельном потоке (автономный режим без отдельного воркера)."""
    session_factory = app.state.session_factory
    pipeline = app.state.inline_pipeline
    if pipeline is None:
        return
    with session_factory() as db:
        site = db.get(Site, site_id)
        job = db.get(CrawlJob, job_id)
        if site is None or job is None:
            return
        pipeline.run_job(db, site, job)


@router.post(
    "/sites/{site_id}/jobs",
    response_model=CrawlJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_indexing_job(
    site_id: str,
    payload: JobCreateRequest,
    request: Request,
    response: Response,
    current_user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db_session),
) -> CrawlJobResponse:
    """Создаёт фоновое задание индексации; если по сайту уже идёт задание, возвращает его (ФТ-03, ВИ-03)."""
    ensure_site_access(db, current_user, site_id)
    site = SiteRepository.get_by_id(db, site_id)
    if site is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Сайт не найден.")

    job, created = JobRepository.create_job(db, site_id=site_id, trigger_type=payload.trigger_type)
    if not created:
        response.status_code = status.HTTP_200_OK
        return CrawlJobResponse.model_validate(job)

    if getattr(request.app.state, "run_inline_jobs", False):
        thread = threading.Thread(
            target=_run_job_in_background_thread,
            args=(request.app, site.id, job.id),
            daemon=True,
        )
        thread.start()

    return CrawlJobResponse.model_validate(job)


@router.get("/sites/{site_id}/jobs", response_model=list[CrawlJobResponse])
def list_site_jobs(
    site_id: str,
    current_user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db_session),
) -> list[CrawlJobResponse]:
    """Возвращает журнал заданий индексации выбранного сайта."""
    ensure_site_access(db, current_user, site_id)
    site = SiteRepository.get_by_id(db, site_id)
    if site is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Сайт не найден.")
    jobs = JobRepository.list_jobs_for_site(db, site_id)
    return [CrawlJobResponse.model_validate(j) for j in jobs]


@router.get("/jobs/{job_id}", response_model=CrawlJobResponse)
def get_job_status(
    job_id: str,
    current_user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db_session),
) -> CrawlJobResponse:
    """Возвращает текущий статус и счётчики обработки задания индексации (ВИ-04, ФТ-04)."""
    job = JobRepository.get_by_id(db, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Задание не найдено.")
    ensure_site_access(db, current_user, job.site_id)
    return CrawlJobResponse.model_validate(job)


@router.get("/jobs/{job_id}/errors", response_model=list[CrawlJobErrorResponse])
def list_job_errors(
    job_id: str,
    current_user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db_session),
) -> list[CrawlJobErrorResponse]:
    """Возвращает детализированный список ошибок по проблемным URL в рамках задания (ФТ-04, НТ-04)."""
    job = JobRepository.get_by_id(db, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Задание не найдено.")
    ensure_site_access(db, current_user, job.site_id)
    errors = JobRepository.list_errors(db, job_id)
    return [CrawlJobErrorResponse.model_validate(e) for e in errors]


@router.post("/jobs/{job_id}/cancel", response_model=CrawlJobResponse)
def cancel_job(
    job_id: str,
    current_user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db_session),
) -> CrawlJobResponse:
    """Отменяет ожидающее или выполняющееся задание индексации."""
    job = JobRepository.get_by_id(db, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Задание не найдено.")
    ensure_site_access(db, current_user, job.site_id)
    cancelled = JobRepository.cancel_job(db, job)
    return CrawlJobResponse.model_validate(cancelled)
