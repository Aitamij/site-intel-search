"""Локальный автономный запуск прототипа (API + Административная панель + Чат-виджет + Демо-сайт)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for rel in (
    "libs/common",
    "services/doc_extractor",
    "services/indexer",
    "services/embedder",
    "services/api",
):
    sys.path.insert(0, str(ROOT / rel))

import uvicorn

from site_search_common.config import AppSettings
from site_search_api.main import create_app


def main() -> None:
    # Генерируем тестовые PDF/DOCX/ODT/RTF-документы для демо-сайта
    sys.path.insert(0, str(ROOT / "demo-site"))
    from generate_fixtures import generate_all

    generate_all(ROOT / "demo-site" / "docs")

    settings = AppSettings(
        database_url=f"sqlite:///{(ROOT / 'local_demo.db').as_posix()}",
        redis_url="memory://",
        opensearch_url=f"memory://{(ROOT / 'local_index.json').as_posix()}",
        embedder_url="local://hashing",
        embedding_dim=256,
        llm_fallback_mode=True,
    )
    app = create_app(settings=settings, run_inline_jobs=True)

    print("==============================================================")
    print("ПК интеллектуального поиска запущен в локальном контуре:")
    print("  Административная панель: http://127.0.0.1:8000/admin/")
    print("  Логин / пароль:          admin / admin123")
    print("  Тестовый демо-сайт:      http://127.0.0.1:8000/demo/index.html")
    print("  OpenAPI Swagger:         http://127.0.0.1:8000/docs")
    print("==============================================================")
    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
