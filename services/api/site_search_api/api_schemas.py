"""Pydantic-схемы запросов и ответов REST API (Административная панель и Чат-виджет)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

from site_search_common.schemas import DocumentFormat, JobStatus, JobTriggerType, UserRole


# --- Аутентификация и управление пользователями (RBAC) ---

class LoginRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=100)
    password: str = Field(..., min_length=4, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    username: str
    full_name: str
    role: UserRole


class AdminProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str
    full_name: str
    role: UserRole
    is_active: bool
    allowed_site_ids: list[str] = Field(default_factory=list)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=4, max_length=128)
    new_password: str = Field(..., min_length=6, max_length=128)


class AssignedSiteSummary(BaseModel):
    id: str
    name: str
    start_url: str


class UserCreateRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=100)
    password: str = Field(..., min_length=6, max_length=128)
    full_name: str = Field(default="", max_length=200)
    role: UserRole = Field(default=UserRole.USER)
    is_active: bool = Field(default=True)
    site_ids: list[str] = Field(default_factory=list)


class UserUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=200)
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)
    role: Optional[UserRole] = None
    is_active: Optional[bool] = None
    site_ids: Optional[list[str]] = None


class UserResponse(BaseModel):
    id: str
    username: str
    full_name: str
    role: UserRole
    is_active: bool
    created_at: datetime
    site_ids: list[str] = Field(default_factory=list)
    sites: list[AssignedSiteSummary] = Field(default_factory=list)


# --- Сайты и настройки обхода (ФТ-01) ---

class SiteCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    start_url: str = Field(..., min_length=8, max_length=1024)
    allowed_hosts: list[str] = Field(default_factory=list)
    max_depth: int = Field(default=3, ge=0, le=10)
    max_pages: int = Field(default=1000, ge=1, le=50000)
    exclude_patterns: list[str] = Field(default_factory=list)
    respect_robots_txt: bool = Field(default=True)
    use_sitemap: bool = Field(default=True)
    max_file_size_mb: int = Field(default=25, ge=1, le=200)

    @field_validator("start_url")
    @classmethod
    def validate_start_url(cls, v: str) -> str:
        parsed = urlparse(v.strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("Укажите корректный стартовый URL со схемой http:// или https://")
        return v.strip()


class SiteUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=255)
    start_url: Optional[str] = Field(default=None, min_length=8, max_length=1024)
    allowed_hosts: Optional[list[str]] = None
    max_depth: Optional[int] = Field(default=None, ge=0, le=10)
    max_pages: Optional[int] = Field(default=None, ge=1, le=50000)
    exclude_patterns: Optional[list[str]] = None
    respect_robots_txt: Optional[bool] = None
    use_sitemap: Optional[bool] = None
    max_file_size_mb: Optional[int] = Field(default=None, ge=1, le=200)
    is_active: Optional[bool] = None

    @field_validator("start_url")
    @classmethod
    def validate_start_url(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        parsed = urlparse(v.strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("Укажите корректный стартовый URL со схемой http:// или https://")
        return v.strip()


class WidgetConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    site_id: str
    public_key: str
    title: str
    accent_color: str
    welcome_message: str
    placeholder_text: str
    is_enabled: bool
    updated_at: datetime


class WidgetConfigUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=120)
    accent_color: Optional[str] = Field(default=None, max_length=16)
    welcome_message: Optional[str] = Field(default=None, min_length=2, max_length=600)
    placeholder_text: Optional[str] = Field(default=None, min_length=2, max_length=160)
    is_enabled: Optional[bool] = None

    @field_validator("accent_color")
    @classmethod
    def validate_color(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", v.strip()):
            raise ValueError("Цвет виджета должен быть в HEX-формате, например #1D4ED8")
        return v.strip().upper()


class EmbedCodeResponse(BaseModel):
    site_id: str
    public_key: str
    script_url: str
    api_base_url: str
    embed_html: str


class SiteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    start_url: str
    allowed_hosts: list[str]
    max_depth: int
    max_pages: int
    exclude_patterns: list[str]
    respect_robots_txt: bool
    use_sitemap: bool
    max_file_size_mb: int
    index_name: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
    widget: Optional[WidgetConfigResponse] = None
    indexed_chunks_count: int = 0
    last_job_status: Optional[str] = None
    last_job_finished_at: Optional[datetime] = None


# --- Задания индексации и ошибки (ФТ-03, ФТ-04) ---

class JobCreateRequest(BaseModel):
    trigger_type: JobTriggerType = Field(default=JobTriggerType.INITIAL)


class CrawlJobErrorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    job_id: str
    url: str
    stage: str
    error_code: str
    message: str
    created_at: datetime


class CrawlJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    site_id: str
    trigger_type: str
    status: str
    pages_crawled: int
    pages_indexed: int
    pages_skipped_listing: int
    documents_discovered: int
    documents_indexed: int
    ocr_pages_processed: int
    chunks_indexed: int
    sources_removed: int
    errors_count: int
    summary_message: Optional[str] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None


# --- Публичный API чат-виджета (ФТ-12..ФТ-18) ---

class PublicWidgetConfigResponse(BaseModel):
    public_key: str
    site_name: str
    title: str
    accent_color: str
    welcome_message: str
    placeholder_text: str
    is_enabled: bool


class ChatMessageRequest(BaseModel):
    session_id: str = Field(..., min_length=4, max_length=128)
    message: str = Field(..., min_length=1, max_length=1500)


class VerifiedSourceItem(BaseModel):
    source_id: str
    title: str
    url: str
    source_format: DocumentFormat
    page_numbers: list[int] = Field(default_factory=list)
    snippet: str
    score: float


class ChatMessageResponse(BaseModel):
    response_type: Literal["results", "clarification", "empty", "error"]
    session_id: str
    message: str
    query_used: Optional[str] = None
    sources: list[VerifiedSourceItem] = Field(default_factory=list)
    elapsed_ms: int = 0
