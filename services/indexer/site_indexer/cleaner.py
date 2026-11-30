"""Очистка HTML с помощью trafilatura, детекция страниц-перечней и сбор ссылок (ФТ-06, ФТ-07)."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import trafilatura
from bs4 import BeautifulSoup

from site_search_common.url_utils import UrlNormalizer


ATTACHMENT_EXTENSIONS: frozenset[str] = frozenset({".pdf", ".doc", ".docx", ".odt", ".rtf"})


@dataclass(frozen=True)
class DiscoveredLink:
    """Обнаруженная на HTML-странице ссылка на страницу или вложение."""

    url: str
    anchor_text: str
    is_attachment: bool


@dataclass
class CleanedHtmlPage:
    """Результат очистки HTML-страницы и анализа ссылок."""

    url: str
    title: str
    text: str
    content_hash: str
    is_listing: bool
    page_links: list[DiscoveredLink] = field(default_factory=list)
    attachment_links: list[DiscoveredLink] = field(default_factory=list)


class ListingPageDetector:
    """Определяет, является ли страница служебным перечнем (список новостей, оглавление) (ФТ-06)."""

    _LISTING_URL_HINTS = ("/news", "/novosti", "/archive", "/catalog", "/documents", "/list", "/tag", "/category")

    def __init__(
        self,
        min_content_chars: int = 80,
        max_link_density: float = 0.65,
    ) -> None:
        self.min_content_chars = min_content_chars
        self.max_link_density = max_link_density

    def is_listing_page(
        self,
        url: str,
        cleaned_text: str,
        soup: BeautifulSoup,
    ) -> bool:
        """Возвращает True, если страницу следует обойти ради ссылок, но не индексировать её текст."""
        text_len = len(cleaned_text.strip())
        if text_len < self.min_content_chars:
            return True

        # Явный маркер data-page-type="listing" или <meta name="page-type" content="listing">
        meta_type = soup.find("meta", attrs={"name": "page-type"})
        if meta_type and str(meta_type.get("content", "")).lower() == "listing":
            return True

        # Если извлечён содержательный текст (не шапка/меню), страница не является простым перечнем
        if text_len >= 600:
            return False

        # Приоритет отдаём <article> перед <main>, т.к. <main> часто содержит боковое меню
        main_block = soup.find("article") or soup.find("main")
        if main_block is None:
            clone = BeautifulSoup(str(soup.body or soup), "lxml")
            for tag in clone(["script", "style", "noscript", "nav", "header", "footer", "aside"]):
                tag.decompose()
            main_block = clone
        else:
            clone = BeautifulSoup(str(main_block), "lxml")
            for tag in clone(["script", "style", "noscript", "nav", "header", "footer", "aside"]):
                tag.decompose()
            main_block = clone

        total_block_text = main_block.get_text(" ", strip=True)
        if not total_block_text:
            return True

        # Исключаем контактные ссылки mailto:/tel: — это часть контента, а не навигационный перечень
        nav_links = [
            a
            for a in main_block.find_all("a", href=True)
            if not str(a["href"]).strip().lower().startswith(("mailto:", "tel:", "#"))
        ]
        link_text_len = sum(len(a.get_text(" ", strip=True)) for a in nav_links)
        link_density = link_text_len / max(len(total_block_text), 1)

        path = urlparse(url).path.lower().rstrip("/")
        is_hint_path = any(
            path.endswith(hint) or path.endswith(f"{hint}/index.html")
            for hint in self._LISTING_URL_HINTS
        )

        if link_density >= self.max_link_density and len(nav_links) >= 4:
            return True
        if is_hint_path and link_density >= 0.45 and text_len < 600:
            return True
        return False


class HtmlContentCleaner:
    """Извлекает заголовок, основной текст (trafilatura + <article>) и ссылки из HTML-страниц (ФТ-06)."""

    _BOILERPLATE_CLASS_RE = re.compile(
        r"(b-tech-message|cookie[-_]?banner|cookie[-_]?notice|browser[-_]?warning|modal[-_]?dialog)",
        re.IGNORECASE,
    )

    def __init__(
        self,
        url_normalizer: UrlNormalizer | None = None,
        listing_detector: ListingPageDetector | None = None,
    ) -> None:
        self.url_normalizer = url_normalizer or UrlNormalizer()
        self.listing_detector = listing_detector or ListingPageDetector()

    def clean(self, html: str, url: str) -> CleanedHtmlPage:
        """Выполняет очистку HTML от навигации/футеров/технических баннеров и собирает ссылки."""
        soup = BeautifulSoup(html, "lxml")
        title = self._extract_title(soup, url)

        page_links, attachment_links = self._discover_links(soup, url)

        # Удаляем технические баннеры (предупреждения о сертификатах/cookie/модалки) до запуска trafilatura
        sanitized_html = self._strip_boilerplate_html(soup)

        # Основной экстрактор — trafilatura (удаляет шапки, меню, подвалы)
        extracted = trafilatura.extract(
            sanitized_html,
            url=url,
            include_comments=False,
            include_tables=True,
            include_links=False,
            favor_recall=True,
        )
        extracted_norm = self._normalize_text(extracted or "")

        # Страховка для страниц с коротким текстом внутри <article> (в том числе с <br/> вместо <p>)
        article_text = self._extract_article_text(soup)
        if article_text and len(article_text) >= 60:
            if not extracted_norm or len(extracted_norm) < int(len(article_text) * 0.65):
                extracted_norm = article_text
            else:
                art_words = set(re.findall(r"[а-яёa-z0-9]{4,}", article_text.lower()))
                ext_words = set(re.findall(r"[а-яёa-z0-9]{4,}", extracted_norm.lower()))
                if art_words and len(art_words & ext_words) / len(art_words) < 0.35:
                    extracted_norm = article_text

        # Fallback: если trafilatura и <article> вернули пусто, берём <main>/<body> без служебных тегов
        if len(extracted_norm) < 60:
            fallback = self._normalize_text(self._fallback_extract_text(soup))
            if len(fallback) > len(extracted_norm):
                extracted_norm = fallback

        cleaned_text = extracted_norm
        is_listing = self.listing_detector.is_listing_page(url, cleaned_text, soup)
        content_hash = hashlib.sha256(cleaned_text.encode("utf-8")).hexdigest()

        return CleanedHtmlPage(
            url=url,
            title=title,
            text=cleaned_text,
            content_hash=content_hash,
            is_listing=is_listing,
            page_links=page_links,
            attachment_links=attachment_links,
        )

    @classmethod
    def _strip_boilerplate_html(cls, soup: BeautifulSoup) -> str:
        clone = BeautifulSoup(str(soup), "lxml")
        for tag in clone.find_all(attrs={"role": "dialog"}):
            tag.decompose()
        for tag in clone.find_all(attrs={"aria-modal": "true"}):
            tag.decompose()
        for tag in clone.find_all(class_=cls._BOILERPLATE_CLASS_RE):
            tag.decompose()
        return str(clone)

    @classmethod
    def _extract_article_text(cls, soup: BeautifulSoup) -> str:
        article = soup.find("article")
        if article is None:
            return ""
        clone = BeautifulSoup(str(article), "lxml")
        for tag in clone(["script", "style", "noscript", "nav", "header", "footer", "aside"]):
            tag.decompose()
        for br in clone.find_all("br"):
            br.replace_with("\n")
        return cls._normalize_text(clone.get_text("\n", strip=True))

    @staticmethod
    def _extract_title(soup: BeautifulSoup, fallback_url: str) -> str:
        h1 = soup.find("h1")
        if h1:
            h1_text = h1.get_text(" ", strip=True)
            if h1_text:
                return h1_text
        if soup.title and soup.title.string:
            t = soup.title.string.strip()
            if t:
                return t
        return fallback_url

    @staticmethod
    def _fallback_extract_text(soup: BeautifulSoup) -> str:
        clone = BeautifulSoup(str(soup), "lxml")
        for tag in clone(["script", "style", "noscript", "nav", "header", "footer", "aside"]):
            tag.decompose()
        container = clone.find("main") or clone.find("article") or clone.body or clone
        blocks: list[str] = []
        for elem in container.find_all(["h1", "h2", "h3", "h4", "p", "li", "tr"]):
            txt = elem.get_text(" ", strip=True)
            if txt and (not blocks or blocks[-1] != txt):
                blocks.append(txt)
        return "\n\n".join(blocks)

    @staticmethod
    def _normalize_text(text: str) -> str:
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
        joined = "\n".join(lines)
        return re.sub(r"\n{3,}", "\n\n", joined).strip()

    def _discover_links(
        self, soup: BeautifulSoup, base_url: str
    ) -> tuple[list[DiscoveredLink], list[DiscoveredLink]]:
        page_links: list[DiscoveredLink] = []
        attachment_links: list[DiscoveredLink] = []
        seen_pages: set[str] = set()
        seen_attachments: set[str] = set()

        # Учитываем HTML-тег <base href="..."> (критично для порталов на платформе gov74.ru и аналогов)
        effective_base = base_url
        base_tag = soup.find("base", href=True)
        if base_tag:
            raw_base = str(base_tag["href"]).strip()
            if raw_base:
                effective_base = urljoin(base_url, raw_base)

        for anchor in soup.find_all("a", href=True):
            raw_href = str(anchor["href"]).strip()
            if not raw_href or raw_href.startswith(("#", "mailto:", "tel:", "javascript:")):
                continue
            low_href = raw_href.lower()
            if any(
                marker in low_href
                for marker in ("easy=true", "special_version=y", "visually_impaired=1", "print=y")
            ):
                continue
            try:
                norm_url = self.url_normalizer.normalize(raw_href, base_url=effective_base)
            except ValueError:
                continue

            anchor_text = anchor.get_text(" ", strip=True)
            ext = os.path.splitext(urlparse(norm_url).path.lower())[1]
            if ext in ATTACHMENT_EXTENSIONS:
                if norm_url not in seen_attachments:
                    seen_attachments.add(norm_url)
                    attachment_links.append(
                        DiscoveredLink(url=norm_url, anchor_text=anchor_text, is_attachment=True)
                    )
            else:
                if norm_url not in seen_pages:
                    seen_pages.add(norm_url)
                    page_links.append(
                        DiscoveredLink(url=norm_url, anchor_text=anchor_text, is_attachment=False)
                    )
        return page_links, attachment_links
