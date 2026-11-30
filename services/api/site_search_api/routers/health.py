"""Проверка работоспособности API-сервера и подключённых компонентов."""

from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter(prefix="/api/v1", tags=["system"])


@router.get("/health")
def health_check(request: Request) -> dict[str, object]:
    """Возвращает состояние API-сервера и конфигурацию бэкендов."""
    settings = request.app.state.settings
    return {
        "status": "ok",
        "service": "site-search-api",
        "version": "0.2.0",
        "opensearch_mode": "memory" if settings.opensearch_url.startswith("memory://") else "opensearch",
        "redis_mode": "memory" if settings.redis_url.startswith("memory://") else "redis",
        "llm_model": settings.llm_model_name,
    }
