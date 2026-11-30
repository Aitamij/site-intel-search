"""Настройка подключения к PostgreSQL (и SQLite для локального тестирования)."""

from __future__ import annotations

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Базовый класс ORM-моделей SQLAlchemy 2.0."""


def create_engine_and_session(database_url: str) -> tuple[Engine, sessionmaker[Session]]:
    """Создаёт движок SQLAlchemy и фабрику сессий."""
    connect_args: dict[str, object] = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    engine = create_engine(
        database_url,
        pool_pre_ping=True,
        future=True,
        connect_args=connect_args,
    )

    if database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    return engine, session_factory


def init_db(engine: Engine) -> None:
    """Создаёт таблицы БД и выполняет совместимую миграцию новых колонок."""
    # Импорт моделей гарантирует их регистрацию в Base.metadata
    from . import models  # noqa: F401

    Base.metadata.create_all(bind=engine)

    # Автоматическая миграция для существующих БД без колонки admin_users.role
    inspector = inspect(engine)
    if "admin_users" in inspector.get_table_names():
        columns = {col["name"] for col in inspector.get_columns("admin_users")}
        if "role" not in columns:
            with engine.begin() as conn:
                conn.execute(
                    text("ALTER TABLE admin_users ADD COLUMN role VARCHAR(32) NOT NULL DEFAULT 'admin'")
                )
