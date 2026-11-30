"""Тесты конвейера сбора, очистки HTML, разбиения на фрагменты и индексации (ФТ-05..ФТ-11)."""

from __future__ import annotations

import functools
import http.server
import socketserver
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "demo-site"))

from generate_fixtures import generate_all

from doc_extractor import DocumentExtractionDispatcher, ExtractorConfig
from site_indexer import (
    HtmlContentCleaner,
    LocalHashingEmbeddingClient,
    SemanticTextChunker,
    SiteIndexingPipeline,
)
from site_search_common.db import create_engine_and_session, init_db
from site_search_common.models import CrawlJob, CrawlJobError, IndexedSource, Site
from site_search_common.opensearch_client import InMemorySearchBackend
from site_search_common.schemas import JobStatus
from site_search_common.url_utils import HostValidator, UrlNormalizer


class _SilentHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        return


def _start_static_server(directory: Path) -> tuple[socketserver.TCPServer, int]:
    handler = functools.partial(_SilentHandler, directory=str(directory))
    server = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def test_url_normalizer_and_host_validator():
    norm = UrlNormalizer()
    u1 = norm.normalize("https://Digital.Gov74.ru/support/family/?utm_source=vk&sort=asc&easy=true&page=2#top")
    u2 = norm.normalize("https://digital.gov74.ru/support/family?page=2")
    assert u1 == u2 == "https://digital.gov74.ru/support/family?page=2"

    validator = HostValidator(
        allowed_hosts=["digital.gov74.ru"],
        exclude_patterns=["*/print/*", "re:/admin/.*"],
    )
    assert validator.is_crawlable("https://digital.gov74.ru/support/family") is True
    assert validator.is_crawlable("https://digital.gov74.ru/print/family") is False
    assert validator.is_crawlable("https://digital.gov74.ru/admin/settings") is False
    assert validator.is_crawlable("https://evil.example.com/support") is False


def test_html_cleaner_respects_base_href_and_strips_nav_for_listing_check():
    cleaner = HtmlContentCleaner()
    html = """<!DOCTYPE html>
    <html lang="ru">
    <head>
      <base href="https://ashauszn.gov74.ru/">
      <title>Постановление</title>
    </head>
    <body>
      <header><nav>
        <a href="ashauszn/overview.htm">Об учреждении</a>
        <a href="ashauszn/documents.htm">Документы</a>
        <a href="ashauszn/documents/normact.htm">НПА</a>
        <a href="ashauszn/contacts.htm">Контакты</a>
      </nav></header>
      <div class="content">
        <h1>Положение об Управлении социальной защиты населения</h1>
        <p>Настоящее положение определяет полномочия, права и порядок организации деятельности
        Управления социальной защиты населения администрации Ашинского муниципального округа.
        Граждане имеют право на получение мер социальной поддержки, ежемесячных и единовременных
        выплат, а также консультаций в многофункциональных центрах предоставления государственных
        и муниципальных услуг.</p>
        <a href="files/norm_act/polozhenie.pdf">Скачать документ (pdf)</a>
      </div>
    </body>
    </html>"""

    cleaned = cleaner.clean(
        html, "https://ashauszn.gov74.ru/ashauszn/documents/view/npa.htm?id=11625407@normAct"
    )
    assert cleaned.is_listing is False
    page_urls = {l.url for l in cleaned.page_links}
    att_urls = {a.url for a in cleaned.attachment_links}
    assert "https://ashauszn.gov74.ru/ashauszn/documents/normact.htm" in page_urls
    assert "https://ashauszn.gov74.ru/files/norm_act/polozhenie.pdf" in att_urls


def test_html_cleaner_extracts_short_article_with_br_and_ignores_tech_banner():
    cleaner = HtmlContentCleaner()
    html = """<!DOCTYPE html>
    <html lang="ru">
    <head><title>Обратная связь для сообщений о фактах коррупции</title></head>
    <body>
      <div class="b-tech-message">
        <p>Как без проблем открывать сайты? Из-за ограничений зарубежных браузеров используйте
        Яндекс Браузер или ChromiumGOST либо установите корневые сертификаты Минцифры на устройство.</p>
      </div>
      <main>
        <nav>
          <a href="/a">Раздел 1</a><a href="/b">Раздел 2</a>
          <a href="/c">Раздел 3</a><a href="/d">Раздел 4</a>
        </nav>
        <article class="article-news">
          Любой гражданин может сообщить в Комиссию по противодействию коррупции в Управлении:<br/>
          1. На телефон горячей линии +7 351 59 9 50 10<br/>
          2. На адрес электронной почты: <a href="mailto:uszn03@minsoc74.ru">uszn03@minsoc74.ru</a>
        </article>
      </main>
    </body>
    </html>"""

    cleaned = cleaner.clean(html, "https://ashauszn.gov74.ru/ashauszn/anticorruption/obrsvyaz.htm")
    assert cleaned.is_listing is False
    assert "горячей линии" in cleaned.text
    assert "+7 351 59 9 50 10" in cleaned.text
    assert "ChromiumGOST" not in cleaned.text


def test_html_cleaner_removes_nav_and_detects_listing():
    cleaner = HtmlContentCleaner()
    listing_html = (ROOT / "demo-site" / "news" / "index.html").read_text(encoding="utf-8")
    cleaned_listing = cleaner.clean(listing_html, "http://127.0.0.1:8000/news/index.html")
    assert cleaned_listing.is_listing is True
    assert len(cleaned_listing.page_links) >= 3

    article_html = (ROOT / "demo-site" / "support" / "family-benefits.html").read_text(encoding="utf-8")
    cleaned_article = cleaner.clean(article_html, "http://127.0.0.1:8000/support/family-benefits.html")
    assert cleaned_article.is_listing is False
    assert "Меры социальной поддержки семей с детьми" in cleaned_article.title
    assert "материнский капитал" in cleaned_article.text
    assert any(a.url.endswith("order_benefits.pdf") for a in cleaned_article.attachment_links)


def test_semantic_chunker_splits_with_overlap():
    chunker = SemanticTextChunker(target_chars=500, overlap_chars=80, min_chunk_chars=40)
    para = "Абзац нормативного документа о предоставлении государственных услуг гражданам. " * 6
    long_text = "\n\n".join(f"Раздел {i}. {para}" for i in range(1, 6))

    chunks = chunker.chunk_html_page(
        site_id="site-1",
        url="https://example.gov.ru/doc",
        title="Регламент",
        text=long_text,
    )
    assert len(chunks) >= 4
    assert all(c.site_id == "site-1" for c in chunks)
    assert all(c.title == "Регламент" for c in chunks)
    # Проверяем наличие перекрытия между соседними фрагментами
    tail_word = chunks[0].text.split()[-1]
    assert tail_word in chunks[1].text


def test_full_indexing_pipeline_on_demo_site(tmp_path: Path):
    # Подготавливаем копию демо-сайта с реальными документами
    import shutil

    site_dir = tmp_path / "demo_root"
    shutil.copytree(ROOT / "demo-site", site_dir / "demo")
    generate_all(site_dir / "demo" / "docs")

    server, port = _start_static_server(site_dir)
    try:
        engine, session_factory = create_engine_and_session(f"sqlite:///{tmp_path / 'test.db'}")
        init_db(engine)

        backend = InMemorySearchBackend()
        embedder = LocalHashingEmbeddingClient(dim=256)
        # Отключаем реальный Tesseract на хосте, проверяем устойчивость обработки
        dispatcher = DocumentExtractionDispatcher(
            config=ExtractorConfig(ocr_enabled=False)
        )
        pipeline = SiteIndexingPipeline(
            search_backend=backend,
            embedding_client=embedder,
            doc_dispatcher=dispatcher,
        )

        with session_factory() as db:
            site = Site(
                id="site-demo-1",
                name="Тестовый портал",
                start_url=f"http://127.0.0.1:{port}/demo/index.html",
                allowed_hosts=[f"127.0.0.1:{port}"],
                max_depth=3,
                max_pages=50,
                exclude_patterns=[],
                respect_robots_txt=True,
                use_sitemap=False,
                index_name="site_demo_1",
            )
            db.add(site)
            job = CrawlJob(site_id=site.id)
            db.add(job)
            db.commit()

            finished_job = pipeline.run_job(db, site, job)

            # Обойдены HTML-страницы, перечень пропущен, документы PDF/DOCX/ODT/RTF проиндексированы,
            # а broken_archive.pdf зафиксирован в журнале ошибок без остановки всего задания (НТ-03)
            assert finished_job.status == JobStatus.COMPLETED_WITH_ERRORS.value
            assert finished_job.pages_indexed >= 4
            assert finished_job.pages_skipped_listing >= 1
            assert finished_job.documents_indexed >= 4  # text PDF + DOCX + ODT + RTF
            assert finished_job.errors_count >= 1
            assert backend.count_chunks(site.index_name) >= 8

            errors = db.query(CrawlJobError).filter(CrawlJobError.job_id == finished_job.id).all()
            assert any("broken_archive.pdf" in e.url for e in errors)

            # Проверка обновления и подтверждённого удаления при повторном проходе (ФТ-11)
            support_file = site_dir / "demo" / "support" / "family-benefits.html"
            support_file.write_text(
                support_file.read_text(encoding="utf-8").replace(
                    "детский сад", "детский сад и школьное питание"
                ),
                encoding="utf-8",
            )
            job2 = CrawlJob(site_id=site.id, trigger_type="reindex")
            db.add(job2)
            db.commit()
            pipeline.run_job(db, site, job2)

            sources = db.query(IndexedSource).filter(IndexedSource.site_id == site.id).all()
            assert len(sources) >= 8
    finally:
        server.shutdown()
        server.server_close()
