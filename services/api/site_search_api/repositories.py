"""Репозитории доступа к PostgreSQL для администраторов, сайтов, виджетов и заданий."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, selectinload

from site_search_common.models import (
    AdminUser,
    CrawlJob,
    CrawlJobError,
    Site,
    UserSiteAccess,
    WidgetConfig,
)
from site_search_common.schemas import JobStatus, JobTriggerType, UserRole

from .api_schemas import (
    SiteCreateRequest,
    SiteUpdateRequest,
    UserCreateRequest,
    UserUpdateRequest,
    WidgetConfigUpdateRequest,
)
from .security import PasswordHasher


class AdminUserRepository:
    """Управление учётными записями администраторов, обычных пользователей и их правами на сайты (RBAC)."""

    @staticmethod
    def get_by_username(db: Session, username: str) -> AdminUser | None:
        return db.execute(
            select(AdminUser)
            .where(AdminUser.username == username)
            .options(selectinload(AdminUser.site_accesses).selectinload(UserSiteAccess.site))
        ).scalar_one_or_none()

    @staticmethod
    def get_by_id(db: Session, user_id: str) -> AdminUser | None:
        return db.execute(
            select(AdminUser)
            .where(AdminUser.id == user_id)
            .options(selectinload(AdminUser.site_accesses).selectinload(UserSiteAccess.site))
        ).scalar_one_or_none()

    @staticmethod
    def list_users(db: Session) -> list[AdminUser]:
        stmt = (
            select(AdminUser)
            .options(selectinload(AdminUser.site_accesses).selectinload(UserSiteAccess.site))
            .order_by(AdminUser.created_at.asc())
        )
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def count_active_admins(db: Session) -> int:
        stmt = select(func.count(AdminUser.id)).where(
            AdminUser.role == UserRole.ADMIN.value,
            AdminUser.is_active.is_(True),
        )
        return int(db.execute(stmt).scalar_one() or 0)

    @staticmethod
    def get_allowed_site_ids(db: Session, user: AdminUser) -> list[str]:
        if user.role == UserRole.ADMIN.value:
            return list(db.execute(select(Site.id)).scalars().all())
        return list(
            db.execute(
                select(UserSiteAccess.site_id).where(UserSiteAccess.user_id == user.id)
            ).scalars().all()
        )

    @classmethod
    def create_user(cls, db: Session, req: UserCreateRequest) -> AdminUser:
        user = AdminUser(
            username=req.username.strip(),
            password_hash=PasswordHasher.hash_password(req.password),
            full_name=req.full_name.strip() or req.username.strip(),
            role=req.role.value,
            is_active=req.is_active,
        )
        db.add(user)
        db.flush()

        if req.role == UserRole.USER and req.site_ids:
            valid_site_ids = set(
                db.execute(select(Site.id).where(Site.id.in_(req.site_ids))).scalars().all()
            )
            for sid in valid_site_ids:
                db.add(UserSiteAccess(user_id=user.id, site_id=sid))

        db.commit()
        db.expire_all()
        return cls.get_by_id(db, user.id)  # type: ignore[return-value]

    @classmethod
    def update_user(cls, db: Session, user: AdminUser, req: UserUpdateRequest) -> AdminUser:
        if req.full_name is not None:
            user.full_name = req.full_name.strip() or user.username
        if req.password is not None:
            user.password_hash = PasswordHasher.hash_password(req.password)
        if req.role is not None:
            user.role = req.role.value
        if req.is_active is not None:
            user.is_active = req.is_active

        # Обновляем привязку доступных сайтов
        if user.role == UserRole.ADMIN.value:
            # Для администратора индивидуальные ограничения не требуются
            for acc in list(user.site_accesses):
                db.delete(acc)
        elif req.site_ids is not None:
            existing_by_site = {acc.site_id: acc for acc in user.site_accesses}
            valid_target = set(
                db.execute(select(Site.id).where(Site.id.in_(req.site_ids))).scalars().all()
            ) if req.site_ids else set()

            for sid, acc in existing_by_site.items():
                if sid not in valid_target:
                    db.delete(acc)
            for sid in valid_target:
                if sid not in existing_by_site:
                    db.add(UserSiteAccess(user_id=user.id, site_id=sid))

        db.commit()
        db.expire_all()
        return cls.get_by_id(db, user.id)  # type: ignore[return-value]

    @staticmethod
    def update_password(db: Session, user: AdminUser, new_password: str) -> AdminUser:
        user.password_hash = PasswordHasher.hash_password(new_password)
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def delete_user(db: Session, user: AdminUser) -> None:
        db.delete(user)
        db.commit()

    @staticmethod
    def ensure_bootstrap_admin(db: Session, username: str, password: str) -> AdminUser:
        existing = AdminUserRepository.get_by_username(db, username)
        if existing:
            if existing.role != UserRole.ADMIN.value:
                existing.role = UserRole.ADMIN.value
                db.commit()
            return existing
        admin = AdminUser(
            username=username,
            password_hash=PasswordHasher.hash_password(password),
            full_name="Администратор системы",
            role=UserRole.ADMIN.value,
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
    def list_sites(db: Session, allowed_site_ids: set[str] | None = None) -> list[Site]:
        stmt = (
            select(Site)
            .options(selectinload(Site.widget), selectinload(Site.jobs))
            .order_by(desc(Site.created_at))
        )
        if allowed_site_ids is not None:
            if not allowed_site_ids:
                return []
            stmt = stmt.where(Site.id.in_(allowed_site_ids))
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
