# Программный комплекс интеллектуального поиска информации на веб-сайтах

Рабочий прототип и проектная документация, разработанные в рамках производственной практики № 2 (ЧелГУ, ООО «Центр информационных технологий Открытый Регион»).

## Архитектура и состав модулей

Репозиторий организован в виде модульного монорепозитория с чётким разделением сервисов для автономного развёртывания в закрытом контуре организации:

| Модуль / директория | Назначение | Ключевые технологии |
| --- | --- | --- |
| `libs/common` | Общие ORM-модели PostgreSQL (включая ролевую привязку `user_site_access`), Pydantic DTO, нормализатор URL, валидатор хостов, детерминированный резервный векторизатор и клиент OpenSearch (BM25 + k-NN + RRF) | SQLAlchemy 2.0, Pydantic, opensearch-py |
| `services/doc_extractor` | Подсистема извлечения текста из вложений `PDF` (с постраничным анализом текстового слоя и CPU OCR `rus+eng`), `DOC`, `DOCX`, `ODT`, `RTF` | pypdf, pypdfium2, pytesseract, python-docx, striprtf |
| `services/indexer` | Конвейер сбора, очистки HTML, отсева страниц-перечней, чанкинга (~2000 символов с перекрытием), векторизации и индексации + фоновый воркер | Scrapy, trafilatura, BeautifulSoup4, httpx |
| `services/embedder` | Локальный HTTP-сервис векторизации текстов с симметричными режимами `passage`/`query` (`bge-m3`, `multilingual-e5-large`) | FastAPI, sentence-transformers |
| `services/api` | Управляющий API-сервер: JWT-авторизация, ролевая модель (`admin`/`user`) и управление пользователями, CRUD сайтов и виджетов, управление заданиями, контекст диалогов (Redis), LLM-маршрутизатор (vLLM Gemma 4) и серверная пост-фильтрация ссылок | FastAPI, PyJWT, Redis, vLLM OpenAI API |
| `frontend/widget` | Встраиваемый чат-виджет с Shadow DOM-изоляцией, карточками первоисточников и диалоговым уточнением запросов | Vanilla JS (ES), Shadow DOM, CSS3 |
| `frontend/admin` | Административная панель управления сайтами, настройками виджета, кодом встраивания, журналом заданий/ошибок, пользователями (`admin`/`user`) и профилем смены пароля | SPA (HTML5, CSS3, Vanilla JS) |
| `demo-site` | Локальный тестовый веб-сайт с HTML-статьями, страницей-перечнем, `robots.txt`, `sitemap.xml` и генератором реальных PDF/DOCX/ODT/RTF-документов | HTML5, ReportLab, python-docx |
| `deploy` | Конфигурация контейнеризации и обратного прокси для изолированного контура | Docker Compose, Nginx, OpenSearch |
| `docs/design_document.md` | Проектная документация по заданиям 3, 4 и 5 (таблицы программных единиц, схемы, структура экранных форм и макеты) | Markdown, Mermaid |

## Быстрый локальный запуск (без Docker / GPU)

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -e ".[dev]"
python scripts/run_local_demo.py
```

После запуска доступны:
- Административная панель: `http://127.0.0.1:8000/admin/` (логин `admin`, пароль `admin123`)
- Тестовый веб-сайт: `http://127.0.0.1:8000/demo/index.html`
- Документация OpenAPI (Swagger UI): `http://127.0.0.1:8000/docs`

## Развёртывание в изолированном контуре (Docker Compose)

```bash
cp .env.example .env
docker compose -f deploy/docker-compose.yml up --build -d
```

Веб-интерфейсы и API публикуются через Nginx на порту `8080`, все хранилища (`PostgreSQL`, `Redis`, `OpenSearch`) и модели (`embedder`, локальный `vLLM`) работают исключительно во внутренней сети Docker.

## Запуск автотестов

Набор включает 18 автоматических проверок (`tests/test_doc_extractor.py`, `tests/test_pipeline.py`, `tests/test_hybrid_search_and_filter.py`, `tests/test_api_e2e.py`):

```bash
pytest -v
```
