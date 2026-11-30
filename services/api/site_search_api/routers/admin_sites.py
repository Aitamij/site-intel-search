"""Административный контроллер управления сайтами и виджетами (ФТ-01, ФТ-02, ФТ-18)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from site_search_common.models import AdminUser, Site
from site_search_common.opensearch_client import SearchIndexBackend
from site_search_common.schemas import UserRole

from ..api_schemas import (
    EmbedCodeResponse,
    SiteCreateRequest,
    SiteResponse,
    SiteUpdateRequest,
    WidgetConfigResponse,
    WidgetConfigUpdateRequest,
)
from ..repositories import AdminUserRepository, SiteRepository, WidgetRepository
from ..security import (
    ensure_site_access,
    get_current_admin,
    get_db_session,
    require_superuser,
)

router = APIRouter(prefix="/api/v1/admin/sites", tags=["admin-sites"])


def _serialize_site(site: Site, search_backend: SearchIndexBackend) -> SiteResponse:
    last_job = site.jobs[0] if site.jobs else None
    chunks_count = 0
    try:
        chunks_count = search_backend.count_chunks(site.index_name)
    except Exception:
        chunks_count = 0

    return SiteResponse(
        id=site.id,
        name=site.name,
        start_url=site.start_url,
        allowed_hosts=list(site.allowed_hosts),
        max_depth=site.max_depth,
        max_pages=site.max_pages,
        exclude_patterns=list(site.exclude_patterns),
        respect_robots_txt=site.respect_robots_txt,
        use_sitemap=site.use_sitemap,
        max_file_size_mb=site.max_file_size_mb,
        index_name=site.index_name,
        is_active=site.is_active,
        created_at=site.created_at,
        updated_at=site.updated_at,
        widget=WidgetConfigResponse.model_validate(site.widget) if site.widget else None,
        indexed_chunks_count=chunks_count,
        last_job_status=last_job.status if last_job else None,
        last_job_finished_at=last_job.finished_at if last_job else None,
    )


@router.get("", response_model=list[SiteResponse])
def list_sites(
    request: Request,
    current_user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db_session),
) -> list[SiteResponse]:
    """Возвращает перечень сайтов, доступных текущему пользователю (администратору — все)."""
    search_backend: SearchIndexBackend = request.app.state.search_backend
    allowed_ids: set[str] | None = None
    if current_user.role != UserRole.ADMIN.value:
        allowed_ids = set(AdminUserRepository.get_allowed_site_ids(db, current_user))
    sites = SiteRepository.list_sites(db, allowed_site_ids=allowed_ids)
    return [_serialize_site(s, search_backend) for s in sites]


@router.post("", response_model=SiteResponse, status_code=status.HTTP_201_CREATED)
def create_site(
    payload: SiteCreateRequest,
    request: Request,
    _admin: AdminUser = Depends(require_superuser),
    db: Session = Depends(get_db_session),
) -> SiteResponse:
    """Регистрирует новый сайт, создаёт привязанный виджет и изолированный индекс OpenSearch (только администратор)."""
    search_backend: SearchIndexBackend = request.app.state.search_backend
    site = SiteRepository.create_site(db, payload)
    search_backend.ensure_index(site.index_name)
    return _serialize_site(site, search_backend)


@router.get("/{site_id}", response_model=SiteResponse)
def get_site(
    site_id: str,
    request: Request,
    current_user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db_session),
) -> SiteResponse:
    """Возвращает подробные настройки конкретного сайта с проверкой прав доступа."""
    ensure_site_access(db, current_user, site_id)
    site = SiteRepository.get_by_id(db, site_id)
    if site is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Сайт не найден.")
    return _serialize_site(site, request.app.state.search_backend)


@router.patch("/{site_id}", response_model=SiteResponse)
def update_site(
    site_id: str,
    payload: SiteUpdateRequest,
    request: Request,
    current_user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db_session),
) -> SiteResponse:
    """Обновляет настройки обхода и границы индексации доступного сайта."""
    ensure_site_access(db, current_user, site_id)
    site = SiteRepository.get_by_id(db, site_id)
    if site is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Сайт не найден.")
    updated = SiteRepository.update_site(db, site, payload)
    return _serialize_site(updated, request.app.state.search_backend)


@router.delete("/{site_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_site(
    site_id: str,
    request: Request,
    _admin: AdminUser = Depends(require_superuser),
    db: Session = Depends(get_db_session),
) -> Response:
    """Удаляет сайт, его виджет, историю заданий и изолированный индекс OpenSearch (только администратор)."""
    site = SiteRepository.get_by_id(db, site_id)
    if site is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Сайт не найден.")
    index_name = site.index_name
    SiteRepository.delete_site(db, site)
    try:
        request.app.state.search_backend.delete_index(index_name)
    except Exception:
        pass
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{site_id}/widget", response_model=WidgetConfigResponse)
def get_site_widget(
    site_id: str,
    current_user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db_session),
) -> WidgetConfigResponse:
    """Возвращает настройки встраиваемого чат-виджета сайта (ФТ-02)."""
    ensure_site_access(db, current_user, site_id)
    widget = WidgetRepository.get_by_site_id(db, site_id)
    if widget is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Виджет сайта не найден.")
    return WidgetConfigResponse.model_validate(widget)


@router.patch("/{site_id}/widget", response_model=WidgetConfigResponse)
def update_site_widget(
    site_id: str,
    payload: WidgetConfigUpdateRequest,
    current_user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db_session),
) -> WidgetConfigResponse:
    """Обновляет заголовок, цвет, приветствие и статус активности чат-виджета (ВИ-02)."""
    ensure_site_access(db, current_user, site_id)
    widget = WidgetRepository.get_by_site_id(db, site_id)
    if widget is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Виджет сайта не найден.")
    updated = WidgetRepository.update_widget(db, widget, payload)
    return WidgetConfigResponse.model_validate(updated)


@router.get("/{site_id}/widget/embed-code", response_model=EmbedCodeResponse)
def get_widget_embed_code(
    site_id: str,
    request: Request,
    current_user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db_session),
) -> EmbedCodeResponse:
    """Генерирует HTML-фрагмент для встраивания чат-виджета на страницы сайта (ФТ-02)."""
    ensure_site_access(db, current_user, site_id)
    widget = WidgetRepository.get_by_site_id(db, site_id)
    if widget is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Виджет сайта не найден.")

    base_url = str(request.base_url).rstrip("/")
    script_url = f"{base_url}/widget/widget.js"
    embed_html = (
        f'<script src="{script_url}" '
        f'data-widget-key="{widget.public_key}" '
        f'data-api-url="{base_url}" defer></script>'
    )
    return EmbedCodeResponse(
        site_id=site_id,
        public_key=widget.public_key,
        script_url=script_url,
        api_base_url=base_url,
        embed_html=embed_html,
    )
