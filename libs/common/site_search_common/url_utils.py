"""Нормализация URL и проверка принадлежности разрешённым границам сайта (ФТ-01, ФТ-05, ФТ-16)."""

from __future__ import annotations

import fnmatch
import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse


DEFAULT_TRACKING_PARAMS: frozenset[str] = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "fbclid",
        "gclid",
        "yclid",
        "ysclid",
        "_openstat",
        "from",
        "sort",
        "order",
        "view",
        "print",
        "print_ver",
        "easy",
        "special_version",
        "visually_impaired",
        "bvi",
        "sphrase_id",
        "clear_cache",
    }
)


class UrlNormalizer:
    """Приводит URL к каноническому виду для устранения дублей при обходе и индексации."""

    def __init__(self, strip_query_params: frozenset[str] | None = None) -> None:
        self.strip_query_params = (
            strip_query_params if strip_query_params is not None else DEFAULT_TRACKING_PARAMS
        )

    def normalize(self, raw_url: str, base_url: str | None = None) -> str:
        """Нормализует ссылку: резолвит относительный путь, очищает трекеры и фрагмент."""
        url = urljoin(base_url, raw_url.strip()) if base_url else raw_url.strip()
        parsed = urlparse(url)
        scheme = parsed.scheme.lower()
        if scheme not in ("http", "https"):
            raise ValueError(f"Недопустимая схема URL: {scheme!r}")

        hostname = (parsed.hostname or "").lower()
        if not hostname:
            raise ValueError(f"Отсутствует имя хоста в URL: {raw_url!r}")

        port = parsed.port
        if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
            port = None
        netloc = f"{hostname}:{port}" if port else hostname

        # Нормализация пути: убираем дублирующиеся слэши и завершающий слэш (кроме корня)
        path = re.sub(r"/{2,}", "/", parsed.path or "/")
        if path != "/" and path.endswith("/"):
            path = path[:-1]

        # Фильтрация и сортировка query-параметров
        filtered_params = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if k.lower() not in self.strip_query_params
        ]
        filtered_params.sort(key=lambda pair: (pair[0], pair[1]))
        query = urlencode(filtered_params, doseq=True)

        return urlunparse((scheme, netloc, path, "", query, ""))

    @staticmethod
    def compute_source_id(normalized_url: str) -> str:
        """Вычисляет стабильный идентификатор источника SHA-256 по нормализованному URL."""
        return hashlib.sha256(normalized_url.encode("utf-8")).hexdigest()[:32]


class HostValidator:
    """Проверяет URL на соответствие разрешённым хостам и маскам исключений сайта."""

    def __init__(
        self,
        allowed_hosts: list[str],
        exclude_patterns: list[str] | None = None,
    ) -> None:
        self.allowed_hosts = {self._normalize_host(h) for h in allowed_hosts if h.strip()}
        self.exclude_patterns = [p.strip() for p in (exclude_patterns or []) if p.strip()]

    @staticmethod
    def _normalize_host(host: str) -> str:
        raw = host.strip().lower()
        if "://" in raw:
            parsed = urlparse(raw)
            if parsed.hostname:
                return f"{parsed.hostname.lower()}:{parsed.port}" if parsed.port else parsed.hostname.lower()
        return raw.rstrip("/")

    def is_host_allowed(self, url: str) -> bool:
        """Проверяет, относится ли хост URL к списку разрешённых хостов сайта."""
        try:
            parsed = urlparse(url)
        except Exception:
            return False
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            return False

        host_only = parsed.hostname.lower()
        host_with_port = f"{host_only}:{parsed.port}" if parsed.port else host_only
        return host_with_port in self.allowed_hosts or host_only in self.allowed_hosts

    def is_excluded(self, url: str) -> bool:
        """Проверяет, попадает ли URL под маски исключений (glob или regex с префиксом re:)."""
        parsed = urlparse(url)
        path_with_query = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        for pattern in self.exclude_patterns:
            if pattern.startswith("re:"):
                regex = pattern[3:]
                if re.search(regex, url) or re.search(regex, path_with_query):
                    return True
            else:
                if fnmatch.fnmatch(url, pattern) or fnmatch.fnmatch(path_with_query, pattern):
                    return True
        return False

    def is_crawlable(self, url: str) -> bool:
        """Проверяет допустимость URL для обхода (разрешённый хост и не в исключениях)."""
        return self.is_host_allowed(url) and not self.is_excluded(url)
