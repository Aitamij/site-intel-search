"""Публичный контроллер встраиваемого чат-виджета (ФТ-12..ФТ-18, НТ-02)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from ..api_schemas import (
    ChatMessageRequest,
    ChatMessageResponse,
    PublicWidgetConfigResponse,
)
from ..repositories import WidgetRepository
from ..search_service import ChatOrchestrationService
from ..security import get_db_session
from ..sessions import SessionStore

router = APIRouter(prefix="/api/v1/widget", tags=["public-widget"])


@router.get("/{public_key}/config", response_model=PublicWidgetConfigResponse)
def get_public_widget_config(
    public_key: str,
    db: Session = Depends(get_db_session),
) -> PublicWidgetConfigResponse:
    """Возвращает публичные настройки оформления чат-виджета по его ключу привязки (ВИ-02)."""
    pair = WidgetRepository.get_by_public_key(db, public_key)
    if pair is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Привязка виджета недействительна или сайт отключён.",
        )
    widget, site = pair
    if not site.is_active or not widget.is_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Поиск для данного сайта временно недоступен.",
        )
    return PublicWidgetConfigResponse(
        public_key=widget.public_key,
        site_name=site.name,
        title=widget.title,
        accent_color=widget.accent_color,
        welcome_message=widget.welcome_message,
        placeholder_text=widget.placeholder_text,
        is_enabled=widget.is_enabled,
    )


@router.post("/{public_key}/chat", response_model=ChatMessageResponse)
def send_widget_message(
    public_key: str,
    payload: ChatMessageRequest,
    request: Request,
    db: Session = Depends(get_db_session),
) -> ChatMessageResponse:
    """Принимает сообщение посетителя, выполняет диалог и гибридный поиск по индексу сайта (ВИ-05, ВИ-06)."""
    pair = WidgetRepository.get_by_public_key(db, public_key)
    if pair is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Привязка виджета недействительна.",
        )
    widget, site = pair
    if not site.is_active or not widget.is_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Поиск для данного сайта временно отключён.",
        )

    orchestrator: ChatOrchestrationService = request.app.state.chat_service
    return orchestrator.handle_message(
        site=site,
        session_id=payload.session_id.strip(),
        user_message=payload.message.strip(),
    )


@router.delete("/{public_key}/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def reset_widget_session(
    public_key: str,
    session_id: str,
    request: Request,
    db: Session = Depends(get_db_session),
) -> Response:
    """Очищает контекст диалоговой сессии посетителя в Redis."""
    pair = WidgetRepository.get_by_public_key(db, public_key)
    if pair is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Привязка виджета недействительна.",
        )
    _, site = pair
    session_store: SessionStore = request.app.state.session_store
    session_store.delete_session(site.id, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
