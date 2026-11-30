"""Точка входа и фабрика FastAPI-приложения управляющего API-сервера."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from doc_extractor.dispatcher import DocumentExtractionDispatcher
from doc_extractor.models import ExtractorConfig
from site_indexer.chunker import SemanticTextChunker
from site_indexer.embed_client import EmbeddingClient, create_embedding_client
from site_indexer.pipeline import SiteIndexingPipeline
from site_search_common.config import AppSettings, get_settings
from site_search_common.db import create_engine_and_session, init_db
from site_search_common.opensearch_client import SearchIndexBackend, create_search_backend

from .llm_agent import DialogAgent, RuleBasedDialogAgent, VllmGemmaDialogAgent
from .repositories import AdminUserRepository
from .routers import admin_jobs, admin_sites, admin_users, auth, health, widget
from .search_service import ChatOrchestrationService
from .security import JwtTokenService
from .sessions import SessionStore, create_session_store


def _project_root() -> Path:
    root = Path(__file__).resolve().parents[3]
    if not (root / "frontend").exists() and Path("/app/frontend").exists():
        return Path("/app")
    return root


def create_app(
    *,
    settings: AppSettings | None = None,
    search_backend: SearchIndexBackend | None = None,
    embedding_client: EmbeddingClient | None = None,
    session_store: SessionStore | None = None,
    dialog_agent: DialogAgent | None = None,
    run_inline_jobs: bool | None = None,
) -> FastAPI:
    """Собирает экземпляр FastAPI со всеми зависимостями, роутерами и статикой прототипа."""
    cfg = settings or get_settings()
    effective_inline_jobs = cfg.run_inline_jobs if run_inline_jobs is None else run_inline_jobs
    engine, session_factory = create_engine_and_session(cfg.database_url)
    init_db(engine)

    with session_factory() as db:
        AdminUserRepository.ensure_bootstrap_admin(
            db,
            username=cfg.admin_bootstrap_username,
            password=cfg.admin_bootstrap_password,
        )

    backend = search_backend or create_search_backend(
        cfg.opensearch_url,
        username=cfg.opensearch_username,
        password=cfg.opensearch_password,
        verify_certs=cfg.opensearch_verify_certs,
        embedding_dim=cfg.embedding_dim,
    )
    embedder = embedding_client or create_embedding_client(
        cfg.embedder_url, embedding_dim=cfg.embedding_dim
    )
    sessions = session_store or create_session_store(
        cfg.redis_url, ttl_seconds=cfg.session_ttl_seconds
    )

    if dialog_agent is None:
        fallback = RuleBasedDialogAgent()
        if cfg.llm_fallback_mode:
            dialog_agent = fallback
        else:
            dialog_agent = VllmGemmaDialogAgent(
                base_url=cfg.llm_base_url,
                api_key=cfg.llm_api_key,
                model_name=cfg.llm_model_name,
                timeout_seconds=cfg.llm_timeout_seconds,
                fallback_agent=fallback,
            )

    inline_pipeline = SiteIndexingPipeline(
        search_backend=backend,
        embedding_client=embedder,
        doc_dispatcher=DocumentExtractionDispatcher(
            config=ExtractorConfig(
                max_file_size_bytes=cfg.doc_max_file_size_mb * 1024 * 1024,
                timeout_seconds=cfg.doc_extraction_timeout_sec,
                ocr_enabled=cfg.ocr_enabled,
                ocr_languages=cfg.ocr_languages,
            )
        ),
        chunker=SemanticTextChunker(
            target_chars=cfg.chunk_target_chars,
            overlap_chars=cfg.chunk_overlap_chars,
        ),
    )

    app = FastAPI(
        title="Программный комплекс интеллектуального поиска информации на веб-сайтах",
        version="0.2.0",
        description="REST API для встраиваемого чат-виджета и административной панели управления.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    app.state.settings = cfg
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.search_backend = backend
    app.state.embedding_client = embedder
    app.state.session_store = sessions
    app.state.dialog_agent = dialog_agent
    app.state.jwt_service = JwtTokenService(
        secret_key=cfg.jwt_secret_key,
        algorithm=cfg.jwt_algorithm,
        expire_minutes=cfg.jwt_expire_minutes,
    )
    app.state.chat_service = ChatOrchestrationService(
        settings=cfg,
        session_store=sessions,
        dialog_agent=dialog_agent,
        embedding_client=embedder,
        search_backend=backend,
    )
    app.state.run_inline_jobs = effective_inline_jobs
    app.state.inline_pipeline = inline_pipeline if effective_inline_jobs else None

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(admin_users.router)
    app.include_router(admin_sites.router)
    app.include_router(admin_jobs.router)
    app.include_router(widget.router)

    # Монтирование статики административной панели, виджета и локального демо-сайта
    root = _project_root()
    widget_dir = root / "frontend" / "widget"
    admin_dir = root / "frontend" / "admin"
    demo_dir = root / "demo-site"

    if widget_dir.exists():
        app.mount("/widget", StaticFiles(directory=str(widget_dir), html=True), name="widget")
    if admin_dir.exists():
        app.mount("/admin", StaticFiles(directory=str(admin_dir), html=True), name="admin")
    if demo_dir.exists():
        app.mount("/demo", StaticFiles(directory=str(demo_dir), html=True), name="demo")

    @app.get("/", include_in_schema=False)
    def root_redirect():
        return RedirectResponse(url="/admin/")

    return app


app = create_app()
