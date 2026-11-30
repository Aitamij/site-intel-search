"""Подсистема сбора, очистки, разбиения на фрагменты и индексации веб-сайтов."""

from .chunker import SemanticTextChunker
from .cleaner import CleanedHtmlPage, DiscoveredLink, HtmlContentCleaner, ListingPageDetector
from .embed_client import EmbeddingClient, HttpEmbeddingClient, LocalHashingEmbeddingClient, create_embedding_client
from .pipeline import HttpSiteCrawler, SiteIndexingPipeline
from .spider import SiteCrawlSpider, run_scrapy_crawl
from .worker import IndexingJobWorker

__all__ = [
    "CleanedHtmlPage",
    "DiscoveredLink",
    "EmbeddingClient",
    "HtmlContentCleaner",
    "HttpEmbeddingClient",
    "HttpSiteCrawler",
    "IndexingJobWorker",
    "ListingPageDetector",
    "LocalHashingEmbeddingClient",
    "SemanticTextChunker",
    "SiteCrawlSpider",
    "SiteIndexingPipeline",
    "create_embedding_client",
    "run_scrapy_crawl",
]
