"""Хранилище контекста диалоговых сессий в Redis (с TTL и привязкой к сайту, ФТ-15, НТ-02)."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field


class DialogTurn(BaseModel):
    """Одна реплика в истории диалога посетителя."""

    role: Literal["user", "assistant"]
    text: str
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class DialogSessionState(BaseModel):
    """Сохраняемое состояние диалоговой сессии, привязанное к конкретному сайту."""

    site_id: str
    session_id: str
    turns: list[DialogTurn] = Field(default_factory=list)
    pending_clarification: bool = False
    last_query: str | None = None
    clarification_count: int = 0

    def append_turn(self, role: Literal["user", "assistant"], text: str, max_turns: int = 12) -> None:
        self.turns.append(DialogTurn(role=role, text=text))
        if len(self.turns) > max_turns:
            self.turns = self.turns[-max_turns:]


@runtime_checkable
class SessionStore(Protocol):
    """Интерфейс оперативного хранилища контекста диалога."""

    def get_session(self, site_id: str, session_id: str) -> DialogSessionState: ...

    def save_session(self, state: DialogSessionState) -> None: ...

    def delete_session(self, site_id: str, session_id: str) -> None: ...


class RedisSessionStore:
    """Хранилище контекста диалога в Redis с изоляцией по site_id и автоистечением TTL."""

    KEY_PREFIX = "sis:session"

    def __init__(self, redis_url: str, ttl_seconds: int = 1800) -> None:
        import redis

        self.ttl_seconds = ttl_seconds
        self._client = redis.Redis.from_url(redis_url, decode_responses=True)

    def _make_key(self, site_id: str, session_id: str) -> str:
        return f"{self.KEY_PREFIX}:{site_id}:{session_id}"

    def get_session(self, site_id: str, session_id: str) -> DialogSessionState:
        raw = self._client.get(self._make_key(site_id, session_id))
        if not raw:
            return DialogSessionState(site_id=site_id, session_id=session_id)
        try:
            state = DialogSessionState.model_validate_json(raw)
            if state.site_id != site_id:
                return DialogSessionState(site_id=site_id, session_id=session_id)
            return state
        except Exception:
            return DialogSessionState(site_id=site_id, session_id=session_id)

    def save_session(self, state: DialogSessionState) -> None:
        key = self._make_key(state.site_id, state.session_id)
        self._client.setex(key, self.ttl_seconds, state.model_dump_json())

    def delete_session(self, site_id: str, session_id: str) -> None:
        self._client.delete(self._make_key(site_id, session_id))


class InMemorySessionStore:
    """Локальное хранилище сессий с TTL для автономного запуска без Redis."""

    def __init__(self, ttl_seconds: int = 1800) -> None:
        self.ttl_seconds = ttl_seconds
        self._store: dict[str, tuple[float, str]] = {}

    @staticmethod
    def _make_key(site_id: str, session_id: str) -> str:
        return f"{site_id}:{session_id}"

    def get_session(self, site_id: str, session_id: str) -> DialogSessionState:
        key = self._make_key(site_id, session_id)
        entry = self._store.get(key)
        if not entry:
            return DialogSessionState(site_id=site_id, session_id=session_id)
        expires_at, raw = entry
        if time.time() > expires_at:
            self._store.pop(key, None)
            return DialogSessionState(site_id=site_id, session_id=session_id)
        return DialogSessionState.model_validate(json.loads(raw))

    def save_session(self, state: DialogSessionState) -> None:
        key = self._make_key(state.site_id, state.session_id)
        self._store[key] = (time.time() + self.ttl_seconds, state.model_dump_json())

    def delete_session(self, site_id: str, session_id: str) -> None:
        self._store.pop(self._make_key(site_id, session_id), None)


def create_session_store(redis_url: str, ttl_seconds: int = 1800) -> SessionStore:
    """Фабрика хранилища сессий (Redis или локальное InMemorySessionStore)."""
    if redis_url.startswith("memory://"):
        return InMemorySessionStore(ttl_seconds=ttl_seconds)
    return RedisSessionStore(redis_url=redis_url, ttl_seconds=ttl_seconds)
