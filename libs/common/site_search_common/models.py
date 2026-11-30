"""ORM-модели хранилища PostgreSQL (сайты, виджеты, администраторы, задания и ошибки)."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .schemas import JobStatus, JobTriggerType, UserRole


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _new_uuid() -> str:
    return str(uuid.uuid4())


def _new_public_key() -> str:
    return f"wgt_{secrets.token_urlsafe(18)}"


class AdminUser(Base):
    """Учётная запись пользователя панели управления (администратор или оператор сайтов, ФТ-18, НТ-02)."""

    __tablename__ = "admin_users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), default="Администратор")
    role: Mapped[str] = mapped_column(String(32), nullable=False, default=UserRole.ADMIN.value)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)

    site_accesses: Mapped[list["UserSiteAccess"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )


class UserSiteAccess(Base):
    """Назначение доступных сайтов обычному пользователю панели (развёртывание в вышестоящей организации)."""

    __tablename__ = "user_site_access"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("admin_users.id", ondelete="CASCADE"), primary_key=True
    )
    site_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sites.id", ondelete="CASCADE"), primary_key=True
    )
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)

    user: Mapped["AdminUser"] = relationship(back_populates="site_accesses")
    site: Mapped["Site"] = relationship(back_populates="user_accesses")


class Site(Base):
    """Зарегистрированный веб-сайт и параметры его обхода (ФТ-01, ФТ-05)."""

    __tablename__ = "sites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    start_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    allowed_hosts: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    max_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    max_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=1000)
    exclude_patterns: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    respect_robots_txt: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    use_sitemap: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    max_file_size_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=25)
    index_name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now
    )

    widget: Mapped[Optional["WidgetConfig"]] = relationship(
        back_populates="site",
        uselist=False,
        cascade="all, delete-orphan",
    )
    jobs: Mapped[list["CrawlJob"]] = relationship(
        back_populates="site",
        cascade="all, delete-orphan",
        order_by="desc(CrawlJob.created_at)",
    )
    sources: Mapped[list["IndexedSource"]] = relationship(
        back_populates="site",
        cascade="all, delete-orphan",
    )
    user_accesses: Mapped[list["UserSiteAccess"]] = relationship(
        back_populates="site",
        cascade="all, delete-orphan",
    )


class WidgetConfig(Base):
    """Привязка встраиваемого чат-виджета к сайту и настройки его оформления (ФТ-02)."""

    __tablename__ = "widgets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    site_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sites.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    public_key: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True, default=_new_public_key
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False, default="Поиск по сайту")
    accent_color: Mapped[str] = mapped_column(String(16), nullable=False, default="#1D4ED8")
    welcome_message: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="Здравствуйте! Опишите, какую информацию или документ вы ищете на сайте.",
    )
    placeholder_text: Mapped[str] = mapped_column(
        String(160), nullable=False, default="Введите вопрос в свободной форме..."
    )
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now
    )

    site: Mapped["Site"] = relationship(back_populates="widget")


class CrawlJob(Base):
    """Фоновое задание первичной или повторной индексации сайта (ФТ-03, ФТ-04, НТ-04)."""

    __tablename__ = "crawl_jobs"
    __table_args__ = (
        Index("ix_crawl_jobs_site_status", "site_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    site_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    trigger_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default=JobTriggerType.INITIAL.value
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=JobStatus.PENDING.value, index=True
    )
    pages_crawled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages_indexed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages_skipped_listing: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    documents_discovered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    documents_indexed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ocr_pages_processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chunks_indexed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sources_removed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    errors_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    site: Mapped["Site"] = relationship(back_populates="jobs")
    errors: Mapped[list["CrawlJobError"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="CrawlJobError.created_at",
    )


class CrawlJobError(Base):
    """Журнал ошибок обработки отдельных страниц и вложений в задании (ФТ-04, НТ-03, НТ-04)."""

    __tablename__ = "crawl_job_errors"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("crawl_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    stage: Mapped[str] = mapped_column(String(64), nullable=False)
    error_code: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)

    job: Mapped["CrawlJob"] = relationship(back_populates="errors")


class IndexedSource(Base):
    """Реестр проиндексированных источников для актуализации и подтверждённого удаления (ФТ-11)."""

    __tablename__ = "indexed_sources"
    __table_args__ = (
        UniqueConstraint("site_id", "source_id", name="uq_indexed_sources_site_source"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    site_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    source_format: Mapped[str] = mapped_column(String(16), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    chunks_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_job_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    missing_runs_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)

    site: Mapped["Site"] = relationship(back_populates="sources")
