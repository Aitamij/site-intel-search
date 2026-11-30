"""Scrapy-паук для рекурсивного обхода веб-сайтов с учётом robots.txt и sitemap.xml (ФТ-05, ФТ-06)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin

import scrapy
from scrapy.crawler import CrawlerProcess
from scrapy.http import Request, Response

from site_search_common.url_utils import HostValidator, UrlNormalizer

from .cleaner import ATTACHMENT_EXTENSIONS, HtmlContentCleaner


@dataclass
class CrawledResource:
    """Собранный краулером ресурс (HTML-страница или бинарное вложение)."""

    url: str
    status_code: int
    content_type: str
    body: bytes
    is_attachment: bool = False
    parent_url: str | None = None
    anchor_text: str | None = None
    error_message: str | None = None


@dataclass
class CrawlBatchResult:
    """Итоги прохода краулера по сайту."""

    pages: list[CrawledResource] = field(default_factory=list)
    attachments: list[CrawledResource] = field(default_factory=list)
    errors: list[tuple[str, str, str]] = field(default_factory=list)  # (url, code, message)
    confirmed_deleted_urls: set[str] = field(default_factory=set)


class SiteCrawlSpider(scrapy.Spider):
    """Scrapy-паук для сбора HTML-страниц и вложений в границах разрешённых хостов (ФТ-05)."""

    name = "site_intel_crawler"

    def __init__(
        self,
        start_url: str,
        allowed_hosts: list[str],
        exclude_patterns: list[str] | None = None,
        use_sitemap: bool = True,
        max_depth: int = 3,
        max_pages: int = 1000,
        collector: CrawlBatchResult | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.normalizer = UrlNormalizer()
        self.validator = HostValidator(allowed_hosts, exclude_patterns)
        self.cleaner = HtmlContentCleaner(url_normalizer=self.normalizer)
        self.start_url_normalized = self.normalizer.normalize(start_url)
        self.use_sitemap = use_sitemap
        self.max_depth = max_depth
        self.max_pages = max_pages
        self.collector = collector if collector is not None else CrawlBatchResult()
        self._visited_urls: set[str] = set()
        self._queued_attachments: set[str] = set()

    def start_requests(self):
        yield Request(
            self.start_url_normalized,
            callback=self.parse_page,
            errback=self.handle_error,
            meta={"depth": 0, "handle_httpstatus_list": [404, 410]},
        )
        if self.use_sitemap:
            sitemap_url = urljoin(self.start_url_normalized, "/sitemap.xml")
            if self.validator.is_host_allowed(sitemap_url):
                yield Request(
                    sitemap_url,
                    callback=self.parse_sitemap,
                    errback=lambda _failure: None,
                    meta={"depth": 0},
                    dont_filter=True,
                )

    def parse_sitemap(self, response: Response):
        """Извлекает ссылки на страницы и вложенные карты из sitemap.xml."""
        if response.status != 200:
            return
        try:
            root = ET.fromstring(response.body)
        except ET.ParseError:
            return

        for elem in root.iter():
            if elem.tag.endswith("loc") and elem.text:
                raw_loc = elem.text.strip()
                try:
                    norm = self.normalizer.normalize(raw_loc)
                except ValueError:
                    continue
                if not self.validator.is_crawlable(norm):
                    continue
                if norm.endswith(".xml"):
                    yield Request(norm, callback=self.parse_sitemap, errback=lambda _f: None)
                elif norm not in self._visited_urls and len(self._visited_urls) < self.max_pages:
                    yield Request(
                        norm,
                        callback=self.parse_page,
                        errback=self.handle_error,
                        meta={"depth": 1, "handle_httpstatus_list": [404, 410]},
                    )

    def parse_page(self, response: Response):
        """Обрабатывает HTML-страницу, проверяет переадресации и планирует переход по ссылкам."""
        try:
            final_url = self.normalizer.normalize(response.url)
        except ValueError:
            return

        # Проверка границ после возможных HTTP-переадресаций (ФТ-05)
        if not self.validator.is_crawlable(final_url):
            return

        if response.status in (404, 410):
            self.collector.confirmed_deleted_urls.add(final_url)
            return
        if response.status >= 400:
            self.collector.errors.append((final_url, f"http_{response.status}", f"HTTP {response.status}"))
            return

        if final_url in self._visited_urls:
            return
        if len(self._visited_urls) >= self.max_pages:
            return
        self._visited_urls.add(final_url)

        content_type = response.headers.get(b"Content-Type", b"").decode("latin1", errors="ignore")
        if "html" not in content_type.lower() and not any(
            final_url.lower().endswith(ext) for ext in (".html", ".htm", "/")
        ):
            # Если по ссылке пришёл документ (PDF/DOCX/и т.д.)
            if any(final_url.lower().endswith(ext) for ext in ATTACHMENT_EXTENSIONS) or "pdf" in content_type.lower():
                self.collector.attachments.append(
                    CrawledResource(
                        url=final_url,
                        status_code=response.status,
                        content_type=content_type,
                        body=response.body,
                        is_attachment=True,
                    )
                )
            return

        self.collector.pages.append(
            CrawledResource(
                url=final_url,
                status_code=response.status,
                content_type=content_type,
                body=response.body,
                is_attachment=False,
            )
        )

        cleaned = self.cleaner.clean(response.text, final_url)
        depth = int(response.meta.get("depth", 0))

        # Сбор вложений
        for att in cleaned.attachment_links:
            if not self.validator.is_crawlable(att.url):
                continue
            if att.url in self._queued_attachments:
                continue
            self._queued_attachments.add(att.url)
            yield Request(
                att.url,
                callback=self.parse_attachment,
                errback=self.handle_error,
                meta={
                    "parent_url": final_url,
                    "anchor_text": att.anchor_text,
                    "handle_httpstatus_list": [404, 410],
                },
            )

        # Рекурсивный переход по внутренним HTML-ссылкам с контролем глубины
        if depth < self.max_depth:
            for link in cleaned.page_links:
                if not self.validator.is_crawlable(link.url):
                    continue
                if link.url not in self._visited_urls and len(self._visited_urls) < self.max_pages:
                    yield Request(
                        link.url,
                        callback=self.parse_page,
                        errback=self.handle_error,
                        meta={"depth": depth + 1, "handle_httpstatus_list": [404, 410]},
                    )

    def parse_attachment(self, response: Response):
        """Сохраняет загруженное вложение после проверки домена редиректа."""
        try:
            final_url = self.normalizer.normalize(response.url)
        except ValueError:
            return
        if not self.validator.is_crawlable(final_url):
            return
        if response.status in (404, 410):
            self.collector.confirmed_deleted_urls.add(final_url)
            return
        if response.status >= 400:
            self.collector.errors.append((final_url, f"http_{response.status}", f"HTTP {response.status}"))
            return

        content_type = response.headers.get(b"Content-Type", b"").decode("latin1", errors="ignore")
        self.collector.attachments.append(
            CrawledResource(
                url=final_url,
                status_code=response.status,
                content_type=content_type,
                body=response.body,
                is_attachment=True,
                parent_url=response.meta.get("parent_url"),
                anchor_text=response.meta.get("anchor_text"),
            )
        )

    def handle_error(self, failure):
        url = getattr(failure.request, "url", "unknown")
        self.collector.errors.append((url, "download_error", str(failure.value)))


def run_scrapy_crawl(
    *,
    start_url: str,
    allowed_hosts: list[str],
    exclude_patterns: list[str] | None = None,
    respect_robots_txt: bool = True,
    use_sitemap: bool = True,
    max_depth: int = 3,
    max_pages: int = 1000,
) -> CrawlBatchResult:
    """Запускает Scrapy-паука в отдельном процессе-контейнере и возвращает собранные ресурсы."""
    collector = CrawlBatchResult()
    process = CrawlerProcess(
        settings={
            "ROBOTSTXT_OBEY": respect_robots_txt,
            "DEPTH_LIMIT": max_depth,
            "CLOSESPIDER_PAGECOUNT": max_pages,
            "USER_AGENT": "SiteIntelSearchBot/0.2 (+https://local-contour.internal)",
            "LOG_LEVEL": "WARNING",
            "REQUEST_FINGERPRINTER_IMPLEMENTATION": "2.7",
            "DOWNLOAD_TIMEOUT": 20,
            "CONCURRENT_REQUESTS": 8,
            "RETRY_ENABLED": True,
            "RETRY_TIMES": 2,
        }
    )
    process.crawl(
        SiteCrawlSpider,
        start_url=start_url,
        allowed_hosts=allowed_hosts,
        exclude_patterns=exclude_patterns or [],
        use_sitemap=use_sitemap,
        max_depth=max_depth,
        max_pages=max_pages,
        collector=collector,
    )
    process.start()
    return collector
