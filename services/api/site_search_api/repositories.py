"""Репозитории доступа к PostgreSQL для администраторов, сайтов, виджетов и заданий."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from site_search_common.models import (
    AdminUser,
    CrawlJob,
    CrawlJobError,
    Site,
    WidgetConfig,
)
from site_search_common.schemas import JobStatus, JobTriggerType

from .api_schemas import SiteCreateRequest, SiteUpdateRequest, WidgetConfigUpdateRequest
from .security import PasswordHasher


class AdminUserRepository:
    """Управление учётными записями администраторов."""

    @staticmethod
    def get_by_username(db: Session, username: str) -> AdminUser | None:
        return db.execute(
            select(AdminUser).where(AdminUser.username == username)
        ).scalar_one_or_none()

    @staticmethod
    def ensure_bootstrap_admin(db: Session, username: str, password: str) -> AdminUser:
        existing = AdminUserRepository.get_by_username(db, username)
        if existing:
            return existing
        admin = AdminUser(
            username=username,
            password_hash=PasswordHasher.hash_password(password),
            full_name="Администратор системы",
            is_active=True,
        )
        db.add(admin)
        db.commit()
        db.refresh(admin)
        return admin


class SiteRepository:
    """CRUD-операции по зарегистрированным сайтам и привязанным виджетам (ФТ-01, ФТ-02)."""

    @staticmethod
    def _extract_default_host(start_url: str) -> str:
        parsed = urlparse(start_url)
        assert parsed.hostname
        host = parsed.hostname.lower()
        return f"{host}:{parsed.port}" if parsed.port else host

    @classmethod
    def create_site(cls, db: Session, req: SiteCreateRequest) -> Site:
        site_id = str(uuid.uuid4())
        allowed_hosts = [h.strip().lower() for h in req.allowed_hosts if h.strip()]
        default_host = cls._extract_default_host(req.start_url)
        if not allowed_hosts:
            allowed_hosts = [default_host]
        elif default_host not in allowed_hosts and urlparse(req.start_url).hostname.lower() not in allowed_hosts:
            allowed_hosts.insert(0, default_host)

        index_name = f"site_{site_id.replace('-', '_')}"
        site = Site(
            id=site_id,
            name=req.name.strip(),
            start_url=req.start_url,
            allowed_hosts=allowed_hosts,
            max_depth=req.max_depth,
            max_pages=req.max_pages,
            exclude_patterns=[p.strip() for p in req.exclude_patterns if p.strip()],
            respect_robots_txt=req.respect_robots_txt,
            use_sitemap=req.use_sitemap,
            max_file_size_mb=req.max_file_size_mb,
            index_name=index_name,
        )
        widget = WidgetConfig(
            site_id=site_id,
            title=f"Поиск — {req.name.strip()[:80]}",
        )
        db.add(site)
        db.add(widget)
        db.commit()
        db.refresh(site)
        return cls.get_by_id(db, site.id)  # type: ignore[return-value]

    @staticmethod
    def list_sites(db: Session) -> list[Site]:
        stmt = (
            select(Site)
            .options(selectinload(Site.widget), selectinload(Site.jobs))
            .order_by(desc(Site.created_at))
        )
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def get_by_id(db: Session, site_id: str) -> Site | None:
        stmt = (
            select(Site)
            .where(Site.id == site_id)
            .options(selectinload(Site.widget), selectinload(Site.jobs))
        )
        return db.execute(stmt).scalar_one_or_none()

    @staticmethod
    def update_site(db: Session, site: Site, req: SiteUpdateRequest) -> Site:
        updates = req.model_dump(exclude_unset=True)
        for field_name, value in updates.items():
            if field_name == "allowed_hosts" and value is not None:
                value = [h.strip().lower() for h in value if h.strip()]
            if field_name == "exclude_patterns" and value is not None:
                value = [p.strip() for p in value if p.strip()]
            setattr(site, field_name, value)
        db.commit()
        db.refresh(site)
        return site

    @staticmethod
    def delete_site(db: Session, site: Site) -> None:
        db.delete(site)
        db.commit()


class WidgetRepository:
    """Доступ к конфигурациям виджетов по site_id и публичному ключу."""

    @staticmethod
    def get_by_site_id(db: Session, site_id: str) -> WidgetConfig | None:
        return db.execute(
            select(WidgetConfig).where(WidgetConfig.site_id == site_id)
        ).scalar_one_or_none()

    @staticmethod
    def get_by_public_key(db: Session, public_key: str) -> tuple[WidgetConfig, Site] | None:
        stmt = (
            select(WidgetConfig)
            .where(WidgetConfig.public_key == public_key)
            .options(selectinload(WidgetConfig.site))
        )
        widget = db.execute(stmt).scalar_one_or_none()
        if widget is None or widget.site is None:
            return None
        return widget, widget.site

    @staticmethod
    def update_widget(db: Session, widget: WidgetConfig, req: WidgetConfigUpdateRequest) -> WidgetConfig:
        for field_name, value in req.model_dump(exclude_unset=True).items():
            setattr(widget, field_name, value)
        db.commit()
        db.refresh(widget)
        return widget


class JobRepository:
    """Управление заданиями индексации с гарантией не более 1 активного задания на сайт (ФТ-03, ФТ-04)."""

    ACTIVE_STATUSES = (JobStatus.PENDING.value, JobStatus.RUNNING.value)

    @classmethod
    def get_active_job(cls, db: Session, site_id: str) -> CrawlJob | None:
        stmt = (
            select(CrawlJob)
            .where(CrawlJob.site_id == site_id, CrawlJob.status.in_(cls.ACTIVE_STATUSES))
            .order_by(desc(CrawlJob.created_at))
            .limit(1)
        )
        return db.execute(stmt).scalar_one_or_none()

    @classmethod
    def create_job(
        cls,
        db: Session,
        site_id: str,
        trigger_type: JobTriggerType = JobTriggerType.INITIAL,
    ) -> tuple[CrawlJob, bool]:
        """Создаёт новое задание в транзакции или возвращает уже активное (created=False)."""
        # Блокировка строки сайта в PostgreSQL исключает гонку при параллельном запуске
        site_stmt = select(Site).where(Site.id == site_id)
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            site_stmt = site_stmt.with_for_update()
        db.execute(site_stmt).scalar_one_or_none()

        active = cls.get_active_job(db, site_id)
        if active is not None:
            return active, False

        job = CrawlJob(
            site_id=site_id,
            trigger_type=trigger_type.value,
            status=JobStatus.PENDING.value,
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        return job, True

    @staticmethod
    def list_jobs_for_site(db: Session, site_id: str, limit: int = 30) -> list[CrawlJob]:
        stmt = (
            select(CrawlJob)
            .where(CrawlJob.site_id == site_id)
            .order_by(desc(CrawlJob.created_at))
            .limit(limit)
        )
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def get_by_id(db: Session, job_id: str) -> CrawlJob | None:
        return db.get(CrawlJob, job_id)

    @staticmethod
    def list_errors(db: Session, job_id: str, limit: int = 200) -> list[CrawlJobError]:
        stmt = (
            select(CrawlJobError)
            .where(CrawlJobError.job_id == job_id)
            .order_by(CrawlJobError.created_at.asc())
            .limit(limit)
        )
        return list(db.execute(stmt).scalars().all())

    @classmethod
    def cancel_job(cls, db: Session, job: CrawlJob) -> CrawlJob:
        if job.status in cls.ACTIVE_STATUSES:
            job.status = JobStatus.CANCELLED.value
            job.finished_at = datetime.now(timezone.utc)
            job.summary_message = "Задание отменено администратором."
            db.commit()
            db.refresh(job)
        return job
