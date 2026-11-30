"""Конфигурация сервисов программного комплекса на базе Pydantic Settings."""

from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Единая конфигурация, загружаемая из переменных окружения и файла .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development")
    log_level: str = Field(default="INFO")

    # PostgreSQL (или sqlite:///... для локального автономного запуска)
    database_url: str = Field(default="sqlite:///./local_dev.db")

    # Redis (или memory:// для автономного запуска без сервера Redis)
    redis_url: str = Field(default="memory://")
    session_ttl_seconds: int = Field(default=1800, ge=60)

    # OpenSearch (или memory:// для автономных тестов)
    opensearch_url: str = Field(default="memory://")
    opensearch_username: str = Field(default="admin")
    opensearch_password: str = Field(default="admin")
    opensearch_verify_certs: bool = Field(default=False)

    # Сервис векторизации
    embedder_url: str = Field(default="local://hashing")
    embedding_backend: str = Field(default="hashing")
    embedding_model_name: str = Field(default="intfloat/multilingual-e5-large")
    embedding_dim: int = Field(default=256, ge=32)

    # Сервис LLM (vLLM OpenAI-compatible API, семейство Gemma 4)
    llm_base_url: str = Field(default="http://localhost:8002/v1")
    llm_api_key: str = Field(default="local-vllm")
    llm_model_name: str = Field(default="google/gemma-4-12b-it")
    llm_timeout_seconds: float = Field(default=20.0)
    llm_fallback_mode: bool = Field(default=True)

    # JWT и первичный администратор
    jwt_secret_key: str = Field(
        default="dev-only-secret-key-change-in-production-32chars"
    )
    jwt_algorithm: str = Field(default="HS256")
    jwt_expire_minutes: int = Field(default=480, ge=5)
    admin_bootstrap_username: str = Field(default="admin")
    admin_bootstrap_password: str = Field(default="admin123")

    # Параметры гибридного поиска и порогов отбора (таблица 27 отчёта)
    search_top_k_bm25: int = Field(default=80, ge=1)
    search_top_k_knn: int = Field(default=80, ge=1)
    search_rrf_k: int = Field(default=60, ge=1)
    search_max_chunks_per_source: int = Field(default=2, ge=1)
    search_candidate_limit: int = Field(default=30, ge=1)
    search_min_rrf_score: float = Field(default=0.005, ge=0.0)
    search_max_sources_in_response: int = Field(default=5, ge=1)
    search_html_priority_boost: float = Field(default=1.35, ge=1.0)

    # Режим выполнения фоновых заданий (false в контейнерном режиме с отдельным воркером indexer)
    run_inline_jobs: bool = Field(default=False)

    # Параметры извлечения документов и чанкинга
    ocr_enabled: bool = Field(default=True)
    ocr_languages: str = Field(default="rus+eng")
    doc_max_file_size_mb: int = Field(default=25, ge=1)
    doc_extraction_timeout_sec: int = Field(default=45, ge=5)
    chunk_target_chars: int = Field(default=2000, ge=200)
    chunk_overlap_chars: int = Field(default=200, ge=0)


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Возвращает кэшированный экземпляр настроек приложения."""
    return AppSettings()
