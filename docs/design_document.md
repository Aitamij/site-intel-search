# Проектирование подсистем и интерфейса программного комплекса интеллектуального поиска информации на веб-сайтах

**Производственная практика № 2 · Задания 3, 4, 5 (с привязкой к реализации Заданий 6 и 7)**  
**Основание:** Спецификация требований (Задание 1, версия 0.1) и Архитектура ПК (Задание 2).  
**Репозиторий исходного кода:** `https://github.com/Aitamij/site-intel-search`

---

## 1. Проектирование подсистемы извлечения текста из документов (Задание 3)

### 1.1 Назначение и порядок работы подсистемы

Подсистема извлечения текста (`services/doc_extractor`) предназначена для преобразования бинарных вложений форматов **PDF, DOC, DOCX, ODT и RTF**, обнаруженных краулером на страницах целевого сайта, в унифицированный текстовый формат с метаданными источников (ФТ-07, ФТ-08, ФТ-09, НТ-03).

```mermaid
flowchart TD
    IN["Входящие байты файла + URL + Content-Type"] --> SIZE{"Размер <= max_file_size_bytes?"}
    SIZE -- "Нет" --> ERR1["ExtractionError: FILE_TOO_LARGE"]
    SIZE -- "Да" --> DET["FormatDetector.detect (magic bytes / MIME / ext)"]
    DET -- "Неизвестен" --> ERR2["ExtractionError: UNSUPPORTED_FORMAT"]
    DET -- "PDF" --> PDF["PdfExtractor (постранично)"]
    DET -- "DOCX / ODT / RTF / DOC" --> OFF["DocxExtractor / OdtExtractor / RtfExtractor / DocExtractor"]
    PDF --> TLA{"TextLayerAnalyzer: текстовый слой пригоден?"}
    TLA -- "Да" --> DIRECT["Извлечение текста страницы (is_ocr=False)"]
    TLA -- "Нет (скан)" --> RENDER["Рендер страницы в растр (pypdfium2, 200 DPI)"]
    RENDER --> OCR["TesseractOcrEngine.recognize (CPU, rus+eng)"]
    OCR --> OCRRES["Текст страницы (is_ocr=True)"]
    DIRECT --> NORM["normalize_extracted_text + SHA-256"]
    OCRRES --> NORM
    OFF --> NORM
    NORM --> OUT["ExtractedDocument -> SemanticTextChunker"]
```

Ключевые проектные решения:
- **Постраничный анализ PDF (`TextLayerAnalyzer`)**: для каждой страницы отдельно оценивается число непробельных символов (`>= 40`), доля читаемых кириллических/латинских символов (`>= 0.55`) и доля «битых» символов замены `\ufffd` (`<= 0.15`). Страницы с текстовым слоем извлекаются напрямую, а отсканированные страницы переводятся в растр через `pypdfium2` и распознаются локально на CPU (`TesseractOcrEngine`, `rus+eng`, ФТ-08).
- **Устойчивость и ограничения (НТ-03)**: контроль лимита размера (`max_file_size_bytes`), таймаута обработки (`ThreadPoolExecutor` с `timeout_seconds`), лимита числа страниц PDF (`max_pdf_pages`) и типизированные коды ошибок (`ExtractionErrorCode`) для записи в журнал задания без остановки обхода остальных файлов.
- **Поддержка устаревшего `.doc`**: каскадная стратегия (конвертация через локальный `LibreOffice --headless` -> `antiword` -> резервный разбор текстовых потоков/RTF).

### 1.2 Разработанные программные единицы подсистемы извлечения текста

#### Таблица 1.1 — Классы и протоколы подсистемы `doc_extractor`

| Программная единица | Модуль (файл) | Тип | Назначение и основные методы | Связанные требования |
| --- | --- | --- | --- | --- |
| `DocumentExtractionDispatcher` | `doc_extractor/dispatcher.py` | Класс (фасад) | Единая точка входа подсистемы. `extract_bytes(...)` проверяет лимит размера, вызывает `FormatDetector`, запускает экстрактор под контролем таймаута, выбирает информативный заголовок через `_choose_title()` (отсекая обрывочные метаданные вида «П», «Закон», «Приложение 1»), вычисляет SHA-256 и формирует `ExtractedDocument`. | ФТ-07, НТ-03 |
| `FormatDetector` | `doc_extractor/detector.py` | Класс | Определяет формат файла по сигнатурам байтов (`%PDF-`, `{\rtf`, OLE2, структура ZIP для DOCX/ODT), MIME-заголовку и расширению URL. Методы: `detect()`, `_detect_zip_office_format()`. | ФТ-07 |
| `TextLayerAnalyzer` | `doc_extractor/detector.py` | Класс | Анализирует качество текстового слоя страницы PDF и принимает решение о необходимости CPU OCR. Метод `analyze(raw_text) -> TextLayerMetrics`. | ФТ-08 |
| `OcrEngine` | `doc_extractor/ocr.py` | Протокол (интерфейс) | Абстракция локального движка распознавания изображений (`is_available()`, `recognize(image, languages)`), позволяющая заменять OCR-реализацию без правки `PdfExtractor`. | ФТ-08, НТ-01, НТ-05 |
| `TesseractOcrEngine` | `doc_extractor/ocr.py` | Класс | Реализация `OcrEngine` на базе локального CPU Tesseract (`rus+eng`). Метод `preprocess_image()` выполняет перевод в градации серого и автоконтраст перед распознаванием. | ФТ-08, НТ-01 |
| `UnavailableOcrEngine` | `doc_extractor/ocr.py` | Класс | Безопасная заглушка при явном отключении OCR конфигурацией. | НТ-03 |
| `BaseDocumentExtractor` | `doc_extractor/extractors.py` | Абстрактный класс | Базовый контракт формат-специфичных обработчиков с методом `extract(data, config)`. | ФТ-07 |
| `PdfExtractor` | `doc_extractor/extractors.py` | Класс | Постраничное чтение PDF (`pypdf`), обработка зашифрованных файлов, проверка текстового слоя через `TextLayerAnalyzer`, рендер сканов (`pypdfium2`) и вызов `OcrEngine`. | ФТ-07, ФТ-08 |
| `DocxExtractor` | `doc_extractor/extractors.py` | Класс | Извлечение абзацев, таблиц и заголовка из метаданных OpenXML (`.docx`) с помощью `python-docx`. | ФТ-07 |
| `OdtExtractor` | `doc_extractor/extractors.py` | Класс | Разбор ZIP-архива OpenDocument (`.odt`): извлечение заголовков/абзацев из `content.xml` и названия из `meta.xml`. | ФТ-07 |
| `RtfExtractor` | `doc_extractor/extractors.py` | Класс | Извлечение текста из `.rtf` с поддержкой кириллицы (`cp1251` / Unicode) через `striprtf`. | ФТ-07 |
| `DocExtractor` | `doc_extractor/extractors.py` | Класс | Извлечение текста из бинарного `.doc` (LibreOffice headless -> `antiword` -> резервный разбор потоков). | ФТ-07 |
| `normalize_extracted_text` | `doc_extractor/extractors.py` | Функция | Склейка переносов слов через дефис на границах строк, нормализация пробелов и переводов строк. | ФТ-07, ФТ-09 |

#### Таблица 1.2 — Модели данных и классификатор ошибок `doc_extractor/models.py`

| Программная единица | Тип | Поля / значения | Назначение |
| --- | --- | --- | --- |
| `ExtractorConfig` | Pydantic-модель | `max_file_size_bytes`, `timeout_seconds`, `max_pdf_pages`, `ocr_enabled`, `ocr_languages`, `ocr_render_dpi`, `min_text_layer_chars`, `min_readable_ratio` | Настройка ограничений и порогов распознавания (НТ-03). |
| `PageText` | Pydantic-модель | `page_number: int \| None`, `text: str`, `is_ocr: bool` | Текст отдельной страницы документа (сохраняет номер страницы PDF для выдачи в виджете, ФТ-09, ФТ-13). |
| `ExtractedDocument` | Pydantic-модель | `source_url`, `parent_url`, `title`, `source_format`, `pages`, `content_hash`, `total_chars`, `ocr_pages_count`, `warnings` | Унифицированный выход подсистемы для передачи в `SemanticTextChunker`. |
| `TextLayerMetrics` | Dataclass | `non_whitespace_chars`, `readable_ratio`, `replacement_ratio`, `is_usable` | Диагностические метрики качества текстового слоя PDF. |
| `ExtractionError` | Исключение | `code: ExtractionErrorCode`, `message: str` | Структурированная ошибка обработки файла для записи в `crawl_job_errors`. |
| `ExtractionErrorCode` | Enum (`StrEnum`) | `file_too_large`, `unsupported_format`, `extraction_timeout`, `corrupted_file`, `encrypted_file`, `ocr_unavailable`, `ocr_failed`, `converter_unavailable`, `empty_content`, `internal_error` | Единый классификатор причин пропуска вложений (ФТ-04, НТ-04). |

---

## 2. Проектирование API-сервера (Задание 4)

### 2.1 Архитектура и поток обработки запроса

Управляющий API-сервер (`services/api`, FastAPI) объединяет два контура:
1. **Административный контур** (`/api/v1/admin/*`) — защищён Bearer JWT (`JwtTokenService`, `get_current_admin`), управляет сайтами, настройками виджетов и фоновыми заданиями индексации в PostgreSQL.
2. **Публичный контур чат-виджета** (`/api/v1/widget/{public_key}/*`) — определяет сайт по публичному ключу виджета, хранит контекст диалога в Redis с изоляцией по `site_id`, взаимодействует с локальной LLM (vLLM, Gemma 4), сервисом векторизации и OpenSearch, и выполняет принудительную серверную пост-фильтрацию выдачи (`ResponsePostFilter`).

```mermaid
sequenceDiagram
    participant W as Чат-виджет
    participant API as API-сервер (FastAPI)
    participant R as Redis (SessionStore)
    participant LLM as Сервис LLM (Gemma 4)
    participant EMB as Сервис векторизации
    participant OS as OpenSearch (site_{id})
    participant PF as ResponsePostFilter

    W->>API: POST /api/v1/widget/{key}/chat (session_id, message)
    API->>R: get_session(site_id, session_id)
    API->>LLM: analyze_intent(site_name, message, history)
    alt Запрос неоднозначен (clarify)
        LLM-->>API: action="clarify", clarification_question
        API->>R: save_session(pending_clarification=True)
        API-->>W: response_type="clarification", sources=[]
    else Запрос определён (search)
        LLM-->>API: action="search", search_query
        API->>EMB: embed_texts([search_query], mode="query")
        API->>OS: hybrid_search(site_{id}, BM25 + k-NN -> RRF)
        alt Нет кандидатов выше порога RRF
            API->>R: save_session()
            API-->>W: response_type="empty", sources=[]
        else Есть кандидаты
            API->>LLM: select_relevant_candidates(query, candidates)
            LLM-->>API: selected_chunk_ids (только ID!)
            API->>PF: build_verified_sources(site_id, allowed_hosts, candidates, IDs)
            PF-->>API: Сгруппированные и проверенные SourceGroup
            API->>R: save_session(pending_clarification=False)
            API-->>W: response_type="results", sources=[...]
        end
    end
```

### 2.2 Контроллеры и REST-эндпоинты API-сервера

#### Таблица 2.1 — Реализованные контроллеры и эндпоинты REST API (`services/api/site_search_api/routers/`)

| Контроллер (роутер) | Метод и URI | Авторизация | Входные параметры / тело | Выходная схема | Назначение и требования |
| --- | --- | --- | --- | --- | --- |
| `health.py` | `GET /api/v1/health` | Публичный | — | JSON (`status`, `opensearch_mode`, `redis_mode`, `llm_model`) | Мониторинг состояния API-сервера. |
| `auth.py` | `POST /api/v1/admin/auth/login` | Публичный | `LoginRequest` (`username`, `password`) | `TokenResponse` (JWT + `role`) | Аутентификация администратора или пользователя сайтов (ФТ-18, НТ-02). |
| `auth.py` | `GET /api/v1/admin/auth/me` | Bearer JWT | — | `AdminProfileResponse` (`role`, `allowed_site_ids`) | Профиль текущего пользователя, его роль и перечень доступных сайтов. |
| `auth.py` | `POST /api/v1/admin/auth/change-password` | Bearer JWT | `ChangePasswordRequest` | `204 No Content` | Смена собственного пароля текущим пользователем панели. |
| `admin_users.py` | `GET /api/v1/admin/users` | Bearer JWT (`admin`) | — | `list[UserResponse]` | Список всех пользователей панели с ролями и назначенными сайтами (RBAC). |
| `admin_users.py` | `POST /api/v1/admin/users` | Bearer JWT (`admin`) | `UserCreateRequest` (`username`, `password`, `role`, `site_ids`) | `UserResponse` (`201`) | Создание пользователя подведомственной организации с указанием доступных ему сайтов. |
| `admin_users.py` | `PATCH /api/v1/admin/users/{user_id}` | Bearer JWT (`admin`) | `UserUpdateRequest` | `UserResponse` | Изменение профиля, роли, статуса активности, пароля и набора доступных сайтов (с защитой последнего администратора). |
| `admin_users.py` | `DELETE /api/v1/admin/users/{user_id}` | Bearer JWT (`admin`) | `user_id` (path) | `204 No Content` | Удаление пользователя (с запретом удаления самого себя и последнего администратора). |
| `admin_sites.py` | `GET /api/v1/admin/sites` | Bearer JWT (`admin`/`user`) | — | `list[SiteResponse]` | Список сайтов (администратору — все; обычному пользователю — только назначенные). |
| `admin_sites.py` | `POST /api/v1/admin/sites` | Bearer JWT (`admin`) | `SiteCreateRequest` | `SiteResponse` (`201`) | Регистрация сайта, создание виджета и индекса OpenSearch (ВИ-01, ФТ-01; только администратор). |
| `admin_sites.py` | `GET /api/v1/admin/sites/{site_id}` | Bearer JWT + доступ к сайту | `site_id` (path) | `SiteResponse` | Детальная карточка настроек сайта (проверка `ensure_site_access`). |
| `admin_sites.py` | `PATCH /api/v1/admin/sites/{site_id}` | Bearer JWT + доступ к сайту | `SiteUpdateRequest` | `SiteResponse` | Обновление границ обхода, глубины и исключений (ФТ-01). |
| `admin_sites.py` | `DELETE /api/v1/admin/sites/{site_id}` | Bearer JWT (`admin`) | `site_id` (path) | `204 No Content` | Удаление сайта, виджета, истории заданий и индекса OpenSearch (только администратор). |
| `admin_sites.py` | `GET /api/v1/admin/sites/{site_id}/widget` | Bearer JWT + доступ к сайту | `site_id` (path) | `WidgetConfigResponse` | Чтение конфигурации чат-виджета (ФТ-02). |
| `admin_sites.py` | `PATCH /api/v1/admin/sites/{site_id}/widget` | Bearer JWT + доступ к сайту | `WidgetConfigUpdateRequest` | `WidgetConfigResponse` | Настройка заголовка, цвета, приветствия и статуса виджета (ВИ-02). |
| `admin_sites.py` | `GET /api/v1/admin/sites/{site_id}/widget/embed-code` | Bearer JWT + доступ к сайту | `site_id` (path) | `EmbedCodeResponse` | Генерация готового `<script>`-кода встраивания (ФТ-02). |
| `admin_jobs.py` | `POST /api/v1/admin/sites/{site_id}/jobs` | Bearer JWT + доступ к сайту | `JobCreateRequest` (`initial` \| `reindex`) | `CrawlJobResponse` (`202` / `200`) | Запуск фонового задания; при активном задании возвращает текущее (ВИ-03, ФТ-03). |
| `admin_jobs.py` | `GET /api/v1/admin/sites/{site_id}/jobs` | Bearer JWT + доступ к сайту | `site_id` (path) | `list[CrawlJobResponse]` | История заданий индексации выбранного сайта. |
| `admin_jobs.py` | `GET /api/v1/admin/jobs/{job_id}` | Bearer JWT + доступ к сайту | `job_id` (path) | `CrawlJobResponse` | Текущий статус и счётчики обработки задания (ВИ-04, ФТ-04). |
| `admin_jobs.py` | `GET /api/v1/admin/jobs/{job_id}/errors` | Bearer JWT + доступ к сайту | `job_id` (path) | `list[CrawlJobErrorResponse]` | Журнал ошибок обработки URL в задании (ФТ-04, НТ-04). |
| `admin_jobs.py` | `POST /api/v1/admin/jobs/{job_id}/cancel` | Bearer JWT + доступ к сайту | `job_id` (path) | `CrawlJobResponse` | Принудительная отмена активного задания. |
| `widget.py` | `GET /api/v1/widget/{public_key}/config` | Ключ виджета | `public_key` (path) | `PublicWidgetConfigResponse` | Публичные параметры оформления виджета; `404`/`403` при отключении (ВИ-02). |
| `widget.py` | `POST /api/v1/widget/{public_key}/chat` | Ключ виджета | `ChatMessageRequest` (`session_id`, `message`) | `ChatMessageResponse` | Диалог и гибридный поиск строго в индексе сайта (ВИ-05, ВИ-06, ФТ-12..ФТ-17). |
| `widget.py` | `DELETE /api/v1/widget/{public_key}/sessions/{session_id}` | Ключ виджета | `public_key`, `session_id` | `204 No Content` | Сброс контекста диалоговой сессии в Redis (ФТ-15). |

### 2.3 Сервисы, репозитории, безопасность и модели данных

#### Таблица 2.2 — Сервисные и инфраструктурные классы API-сервера (`services/api/site_search_api/`)

| Программная единица | Модуль (файл) | Тип | Назначение и ключевые методы | Связанные требования |
| --- | --- | --- | --- | --- |
| `create_app` | `main.py` | Фабрика | Инициализация БД, первичного администратора, Redis, OpenSearch, Embedder, LLM, CORS, роутеров и статики UI. | НТ-01, НТ-05 |
| `ChatOrchestrationService` | `search_service.py` | Сервис | `handle_message(site, session_id, user_message)`: оркестрация диалога, симметричной векторизации, гибридного поиска RRF, оценки порога, отбора ID и пост-фильтрации. | ФТ-12..ФТ-17 |
| `ResponsePostFilter` | `post_filter.py` | Сервис безопасности | `build_verified_sources(...)`: отклоняет вымышленные `chunk_id`, чужой `site_id` и URL вне `allowed_hosts`; очищает URL от параметров версии для слабовидящих и печати (`easy`, `special_version`, `print`), дедуплицирует по каноническому URL, отсекает слабый хвост (`< 45%` от максимума) и упорядочивает выдачу с приоритетом веб-страниц (`HTML`) перед вложениями. | ФТ-13, ФТ-16, НТ-06 |
| `DialogAgent` | `llm_agent.py` | Протокол | Единый интерфейс LLM-маршрутизатора (`analyze_intent()`, `select_relevant_candidates()`). | ФТ-14, НТ-05 |
| `VllmGemmaDialogAgent` | `llm_agent.py` | Класс | Клиент локального vLLM (Gemma 4, OpenAI-совместимый JSON-режим) со строгим системным промптом против генерации фактов и prompt-injection. | ФТ-14, ФТ-16, НТ-01 |
| `RuleBasedDialogAgent` | `llm_agent.py` | Класс | Детерминированный резервный маршрутизатор (защита от инъекций, уточнение неоднозначных запросов, склейка контекста) для автономной работы и тестирования без GPU. | ФТ-14, НТ-03 |
| `SessionStore` / `RedisSessionStore` / `InMemorySessionStore` | `sessions.py` | Протокол / Классы | Хранение контекста диалога (`DialogSessionState`) по ключу `sis:session:{site_id}:{session_id}` с TTL и изоляцией между сайтами. | ФТ-15, НТ-02 |
| `PasswordHasher` / `JwtTokenService` / `get_current_admin` / `require_superuser` / `ensure_site_access` | `security.py` | Классы / Зависимости | Хэширование паролей (`PBKDF2-HMAC-SHA256`), выпуск и проверка Bearer JWT с ролью, контроль прав администратора (`require_superuser`) и проверка доступа обычного пользователя к конкретному сайту (`ensure_site_access`). | ФТ-18, НТ-02 |
| `AdminUserRepository`, `SiteRepository`, `WidgetRepository`, `JobRepository` | `repositories.py` | Репозитории | Доступ к PostgreSQL: управление пользователями и их матрицей сайтов (`user_site_access`), фильтрация сайтов по правам пользователя; `JobRepository.create_job()` использует блокировку `FOR UPDATE` (не более 1 активного задания на сайт). | ФТ-01..ФТ-04, НТ-02 |

#### Таблица 2.3 — Схема постоянного хранилища PostgreSQL (`libs/common/site_search_common/models.py`)

| ORM-модель (таблица БД) | Ключевые столбцы | Связи и ограничения | Назначение |
| --- | --- | --- | --- |
| `AdminUser` (`admin_users`) | `id`, `username` (UNIQUE), `password_hash`, `full_name`, `role` (`admin` \| `user`), `is_active`, `created_at` | `1:N` с `UserSiteAccess` | Учётные записи администраторов вышестоящей организации и операторов сайтов (ФТ-18, НТ-02). |
| `UserSiteAccess` (`user_site_access`) | `user_id` (FK, PK), `site_id` (FK, PK), `granted_at` | `CASCADE` при удалении пользователя или сайта | Матрица назначения доступных сайтов обычным пользователям панели (RBAC). |
| `Site` (`sites`) | `id`, `name`, `start_url`, `allowed_hosts` (JSON), `max_depth`, `max_pages`, `exclude_patterns` (JSON), `respect_robots_txt`, `use_sitemap`, `max_file_size_mb`, `index_name` (UNIQUE), `is_active` | `1:1` с `WidgetConfig`, `1:N` с `CrawlJob` и `IndexedSource` | Конфигурация подключённого веб-сайта и привязка изолированного индекса (ФТ-01, НТ-02). |
| `WidgetConfig` (`widgets`) | `id`, `site_id` (FK, UNIQUE), `public_key` (UNIQUE), `title`, `accent_color`, `welcome_message`, `placeholder_text`, `is_enabled` | `CASCADE` при удалении сайта | Привязка и оформление встраиваемого чат-виджета (ФТ-02). |
| `CrawlJob` (`crawl_jobs`) | `id`, `site_id` (FK), `trigger_type`, `status`, `pages_crawled`, `pages_indexed`, `pages_skipped_listing`, `documents_discovered`, `documents_indexed`, `ocr_pages_processed`, `chunks_indexed`, `sources_removed`, `errors_count`, `started_at`, `finished_at` | Индекс `(site_id, status)`, `1:N` с `CrawlJobError` | Состояние, прогресс и статистика фоновой индексации (ФТ-03, ФТ-04, НТ-04). |
| `CrawlJobError` (`crawl_job_errors`) | `id`, `job_id` (FK), `url`, `stage`, `error_code`, `message`, `created_at` | `CASCADE` при удалении задания | Детальный журнал ошибок отдельных страниц и вложений (НТ-03, НТ-04). |
| `IndexedSource` (`indexed_sources`) | `id`, `site_id` (FK), `source_id`, `url`, `title`, `source_format`, `content_hash`, `chunks_count`, `missing_runs_count`, `last_seen_at` | `UNIQUE(site_id, source_id)` | Реестр источников для актуализации и подтверждённого удаления (ФТ-11). |

---

## 3. Проектирование интерфейса пользователя (Задание 5)

### 3.1 Навигационная структура экранных форм

Пользовательский интерфейс комплекса разделён на два независимых приложения:
- **Чат-виджет** (`frontend/widget/widget.js`) — автономный JavaScript-компонент, встраиваемый на страницы сайта в изолированном **Shadow DOM** (исключает конфликты стилей с вёрсткой хост-сайта).
- **Административная панель** (`frontend/admin/`) — одностраничное веб-приложение (SPA) для настройки сайтов, оформления виджетов и мониторинга индексации.

```mermaid
flowchart LR
    subgraph ADMIN["Административная панель (/admin/)"]
        L["Экран 1: Авторизация"] -->|JWT + роль| D["Экран 2: Реестр сайтов + KPI"]
        D -->|"+ Подключить сайт (admin)"| M["Модальная форма регистрации сайта (ВИ-01)"]
        M -->|Сохранено| SD["Экран 3: Карточка сайта"]
        D -->|Выбор сайта| SD
        D -->|"Профиль и пользователи"| PROF["Экран 4: Профиль и пользователи (RBAC)"]
        PROF -->|"+ Создать / Настроить (admin)"| UMOD["Модальная форма пользователя + чекбоксы сайтов"]
        SD --> T1["Вкладка 3.1: Настройки обхода (ФТ-01)"]
        SD --> T2["Вкладка 3.2: Виджет и встраивание (ВИ-02)"]
        SD --> T3["Вкладка 3.3: Индексация и журнал (ВИ-03, ВИ-04)"]
        T3 -->|Выбор задания| ERR["Панель журнала ошибок по URL"]
    end

    subgraph WIDGET["Чат-виджет на веб-сайте посетителя"]
        FAB["Свёрнутый лаунчер (FAB)"] -->|Клик| CHAT["Окно диалога (Shadow DOM)"]
        CHAT --> ST1["Приветствие / Ввод запроса"]
        ST1 --> ST2["Уточняющий вопрос агента (ВИ-06)"]
        ST2 --> ST3["Карточки первоисточников (ВИ-05, ВИ-07)"]
        ST1 --> ST3
        ST1 --> ST4["Пустая выдача / Техническая ошибка (ФТ-17)"]
    end

    T2 -. "Код <script data-widget-key>" .-> FAB
```

### 3.2 Структура экранных форм административной панели

#### Таблица 3.1 — Экранные формы и элементы управления административной панели (`frontend/admin/`)

| Экран / форма | Элементы интерфейса и поля | Валидация и обратная связь | Взаимодействие с API | Варианты использования |
| --- | --- | --- | --- | --- |
| **Экран 1. Авторизация** (`#login-screen`) | Поля «Имя пользователя», «Пароль», кнопка «Войти», блок ошибок. | Проверка заполненности; при 401 — inline-сообщение об ошибке. | `POST /api/v1/admin/auth/login`, `GET /api/v1/admin/auth/me` | ФТ-18, НТ-02 |
| **Экран 2. Реестр подключённых сайтов** (`#view-dashboard`) | Сайдбар со списком сайтов и индикатором API health; 3 KPI-карточки (сайтов, активных, всего фрагментов); таблица сайтов со статусом и кнопками «Настройки», «Виджет», «Индексация». | Мгновенное обновление статуса; переход к карточке выбранного сайта. | `GET /api/v1/admin/sites`, `GET /api/v1/health` | ВИ-01 |
| **Модальная форма «Подключение нового веб-сайта»** (`#create-site-modal`) | Наименование, стартовый URL, разрешённые хосты, глубина обхода (`0..10`), лимит страниц, маски исключений. | Проверка схемы `http(s)://`, автоподстановка хоста из URL, показ серверных ошибок валидации. | `POST /api/v1/admin/sites` | ВИ-01, ФТ-01 |
| **Экран 3.1. Вкладка «Настройки обхода»** (`#tab-settings`) | Редактирование всех параметров сайта, чекбоксы `robots.txt`, `sitemap.xml`, флаг активности, лимит размера вложения (МБ), кнопка «Удалить сайт». | Подтверждение удаления сайта, toast-уведомление о сохранении. | `PATCH /api/v1/admin/sites/{id}`, `DELETE /api/v1/admin/sites/{id}` | ВИ-01, ФТ-01 |
| **Экран 3.2. Вкладка «Виджет и встраивание»** (`#tab-widget`) | Поля заголовка, цвета (`color` picker + HEX), приветствия, placeholder, переключатель активности; **живой предпросмотр окна чата**; блок готового `<script>`-кода с кнопкой «Копировать код» и ссылкой «Открыть живой стенд». | Проверка HEX-формата `#RRGGBB`, моментальное обновление предпросмотра при вводе. | `GET/PATCH /api/v1/admin/sites/{id}/widget`, `GET .../embed-code` | ВИ-02, ФТ-02 |
| **Экран 3.3. Вкладка «Индексация и журнал заданий»** (`#tab-jobs`) | Кнопки «Первичная индексация» и «Повторная индексация»; баннер активного задания со счётчиками и кнопкой «Отменить»; таблица истории заданий; раскрываемая таблица ошибок задания (этап, код, URL, причина). | Автоопрос активного задания каждые 2 с с живым обновлением счётчиков; автоматический сброс панели ошибок (`resetJobErrorsPanel()`) при переключении сайта, вкладок или создании нового сайта. | `POST/GET .../jobs`, `GET /api/v1/admin/jobs/{id}[/errors]`, `POST .../cancel` | ВИ-03, ВИ-04, ФТ-03, ФТ-04 |
| **Экран 4. Профиль и управление пользователями** (`#view-profile`) | Карточка текущего профиля (логин, ФИО, бейдж роли, список доступных сайтов); форма смены собственного пароля; таблица пользователей (только для `admin`: логин, ФИО, роль, статус, бейджи назначенных сайтов, действия). | Для роли `user` скрываются кнопки создания/удаления сайтов и таблица пользователей; смена пароля валидирует длину (`>= 6` символов) и совпадение текущего пароля. | `GET /api/v1/admin/auth/me`, `POST .../change-password`, `GET/DELETE /api/v1/admin/users` | ФТ-18, НТ-02 |
| **Модальная форма «Создание / настройка пользователя»** (`#user-modal`) | Логин, ФИО/организация, пароль (опционален при редактировании), выбор роли (`user` / `admin`), флаг активности, **список чекбоксов «Доступные сайты»**. | При выборе роли `admin` блок чекбоксов скрывается (полный доступ ко всем сайтам); защита от самоблокировки и понижения последнего администратора. | `POST /api/v1/admin/users`, `PATCH /api/v1/admin/users/{id}` | ФТ-18, НТ-02 |

### 3.3 Структура и программные единицы чат-виджета

#### Таблица 3.2 — Состояния и программные единицы чат-виджета (`frontend/widget/widget.js`)

| Программная единица / состояние | Описание работы и отображаемые элементы | Связанные требования |
| --- | --- | --- |
| `autoMount()` / `window.SiteIntelWidget.init()` | Считывает `data-widget-key` и `data-api-url` из тега `<script>`, создаёт контейнер с изолированным `ShadowRoot` и инициализирует экземпляр `SiteIntelWidget`. | ФТ-02, ВИ-02 |
| `SiteIntelWidget.init()` | Загружает оформление с `GET /api/v1/widget/{key}/config`. При 403/404 или сетевом сбое переводит виджет в безопасное состояние «Поиск временно недоступен» с блокировкой ввода. | ВИ-02 |
| Свёрнутое состояние (`.sis-fab`) | Фиксированная кнопка в правом нижнем углу сайта в акцентном цвете сайта с заголовком виджета. | ФТ-02 |
| Состояние загрузки (`showTyping()`) | Анимированный индикатор поиска и блокировка повторной отправки формы до прихода ответа. | ВИ-05 |
| Состояние уточнения (`response_type === "clarification"`) | Карточка с бейджем «Уточнение запроса» и вопросом агента; ответ пользователя отправляется в ту же сессию (`sessionStorage`). | ВИ-06, ФТ-14, ФТ-15 |
| Состояние выдачи (`appendResultsMessage()`) | Список верифицированных карточек первоисточников: бейдж формата (`Веб-страница`, `PDF`, `DOCX`, `ODT`, `RTF`, `DOC`), бейдж страниц (`Стр. 1, 2`), официальный заголовок-ссылка (`target="_blank" rel="noopener noreferrer"`), текстовый фрагмент и URL источника. | ВИ-05, ВИ-07, ФТ-13, ФТ-16 |
| Состояния пустой выдачи и ошибки (`empty` / `error`) | Отчётливо различаемые карточки с бейджами «Материалы не найдены» (рекомендация уточнить запрос) и «Ошибка» (при техническом сбое). | ФТ-17 |
| `resetDialog()` | Вызывает `DELETE /api/v1/widget/{key}/sessions/{session_id}`, генерирует новый `session_id` и очищает историю сообщений. | ФТ-15 |

### 3.4 Макеты экранных форм

#### Рисунок 3.1 — Макет встраиваемого чат-виджета (основные состояния)

![Макет чат-виджета](./mockups/mockup_chat_widget.png)

#### Рисунок 3.2 — Макет административной панели: экран авторизации и реестр сайтов

![Макет авторизации и реестра сайтов](./mockups/mockup_admin_login_dashboard.png)

#### Рисунок 3.3 — Макет карточки сайта: настройка виджета, код встраивания и мониторинг индексации с журналом ошибок

![Макет вкладок виджета и индексации](./mockups/mockup_admin_widget_jobs.png)

#### Рисунок 3.4 — Макет профиля администратора и управления пользователями с назначением доступных сайтов (RBAC)

![Макет профиля и управления пользователями](./mockups/mockup_admin_users_profile.png)

---

## 4. Программные единицы конвейера индексации, векторизации и поиска (Задания 6 и 7)

#### Таблица 4.1 — Разработанные модули и программные единицы конвейера сбора и индексации

| Программная единица | Модуль (файл) | Тип | Назначение и основные методы | Связанные требования |
| --- | --- | --- | --- | --- |
| `UrlNormalizer` | `libs/common/.../url_utils.py` | Класс | `normalize()`, `compute_source_id()`: приведение ссылок к каноническому виду, удаление трекинговых, печатных и параметров версии для слабовидящих (`utm_*`, `sort`, `print`, `easy`, `special_version`, `visually_impaired`, `bvi`), расчёт SHA-256 `source_id`. | ФТ-05, ФТ-11 |
| `HostValidator` | `libs/common/.../url_utils.py` | Класс | `is_host_allowed()`, `is_excluded()`, `is_crawlable()`: контроль разрешённых хостов (включая после HTTP-редиректов) и масок исключений (`glob` и `re:`). | ФТ-01, ФТ-05, ФТ-16 |
| `SiteCrawlSpider` / `run_scrapy_crawl` | `services/indexer/.../spider.py` | Класс Scrapy / Функция | Рекурсивный обход сайта на базе Scrapy с учётом `robots.txt`, `sitemap.xml`, глубины, лимита страниц, проверки редиректов и сбора вложений. | ФТ-05, ФТ-06 |
| `HttpSiteCrawler` | `services/indexer/.../pipeline.py` | Класс | Многоразовый HTTP-краулер с поддержкой `robots.txt`, `sitemap.xml`, проверки редиректов, коллбэков живого прогресса (`progress_callback`) и немедленной отмены (`is_cancelled`). | ФТ-05, ФТ-07 |
| `HtmlContentCleaner` / `ListingPageDetector` | `services/indexer/.../cleaner.py` | Классы | Очистка HTML от шапок/меню/футеров и технических баннеров (`_strip_boilerplate_html`) через `trafilatura` со страховкой извлечения коротких страниц из `<article>` (`_extract_article_text`, включая `<br/>`), учёт `<base href="...">`, пропуск ссылок версии для слабовидящих/печати, определение страниц-перечней (порог от 80 символов, приоритет `<article>`, исключение `mailto:`/`tel:` из плотности ссылок). | ФТ-06, ФТ-07 |
| `SemanticTextChunker` | `services/indexer/.../chunker.py` | Класс | `chunk_html_page()`, `chunk_extracted_document()`: разбиение текста по границам абзацев и предложений (~2 000 символов с перекрытием 200 символов) с сохранением `site_id`, `url`, `title`, `source_format`, `page_number`. | ФТ-09 |
| `OpenSearchBackend` / `InMemorySearchBackend` / `fuse_rrf` / `_cap_chunks_per_source` | `libs/common/.../opensearch_client.py` | Классы / Функции | Изолированные индексы `site_{id}` с русским морфологическим анализатором и `knn_vector` (HNSW, cosine); атомарная замена фрагментов (`replace_source_chunks`), гибридный поиск BM25 + k-NN (окно `80/80`), ограничение до 2 фрагментов на источник перед RRF и повышающий коэффициент для HTML-страниц (`html_boost=1.35`). | ФТ-10, ФТ-11, ФТ-12, ФТ-13 |
| `SiteIndexingPipeline` | `services/indexer/.../pipeline.py` | Класс | `run_job()`: сквозной конвейер «обход -> очистка HTML / извлечение документов -> чанкинг -> векторизация -> запись в OpenSearch -> подтверждённое удаление устаревших источников -> фиксация ошибок» с поддержкой отмены и безопасного `db.rollback()`. | ФТ-05..ФТ-11, НТ-03 |
| `IndexingJobWorker` | `services/indexer/.../worker.py` | Класс | Фоновый процесс опроса очереди `crawl_jobs` в PostgreSQL (`SELECT ... FOR UPDATE SKIP LOCKED`) и запуска `SiteIndexingPipeline`. | ФТ-03, НТ-04 |
| `SentenceTransformerBackend` / `HashingFallbackBackend` / `create_embedder_app` | `services/embedder/...` | Классы / FastAPI | Локальный HTTP-сервис векторизации (`POST /v1/embeddings`, `GET /health`) с симметричной обработкой режимов `passage`/`query` (включая префиксы для семейства `e5`). | ФТ-10, НТ-01, НТ-05 |

---

## 5. Проверка готовности прототипа (соответствие разделу 6 Спецификации)

Проведена автоматизированная проверка сборки (`pytest -v` — **18 / 18 PASSED**) на локальном тестовом стенде (`demo-site/`) и контрольная индексация реального государственного портала `https://ashauszn.gov74.ru/` (270 страниц, 184 вложенных документа, 5 242 фрагмента):

| Набор тестов (`tests/`) | Проверяемые требования | Результат |
| --- | --- | --- |
| `test_doc_extractor.py` (5 тестов) | ФТ-07, ФТ-08, НТ-03 (PDF текст + страницы, PDF скан -> CPU OCR `rus+eng`, DOCX с таблицами, ODT, RTF, лимит размера, битый PDF, неподдерживаемый формат) | **5 / 5 PASSED** |
| `test_pipeline.py` (6 тестов) | ФТ-05, ФТ-06, ФТ-09, ФТ-11 (нормализация URL и отсечение `?easy=true`, `<base href>`, извлечение коротких `<article>` с `<br/>` и отсечение технических баннеров, валидатор хостов/масок, отсев перечней, чанкинг с перекрытием, полный обход `demo-site`, фиксация `broken_archive.pdf` в журнале ошибок, повторная индексация) | **6 / 6 PASSED** |
| `test_hybrid_search_and_filter.py` (4 теста) | ФТ-12, ФТ-13, ФТ-16, НТ-06 (русская морфология BM25, семантический поиск «появление малыша», устойчивость к опечатке «корупция», блокировка вымышленных ID и чужих доменов в `ResponsePostFilter`, приоритет HTML-страниц над PDF, очистка параметров версии для слабовидящих и дедупликация ссылок, группировка страниц PDF) | **4 / 4 PASSED** |
| `test_api_e2e.py` (3 теста) | БТ-01..БТ-04, ВИ-01..ВИ-07, ФТ-01..ФТ-18, НТ-02 (сервис эмбеддингов, JWT-защита, регистрация 2 сайтов, виджет и код встраивания, фоновая индексация и журнал ошибок, диалог с уточнением, защита от prompt-injection, изоляция 2 сайтов, ролевая модель RBAC с созданием пользователей и разграничением доступа по сайтам, смена пароля) | **3 / 3 PASSED** |
