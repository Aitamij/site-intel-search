"""Локальный сервис векторизации текстов (ФТ-10, НТ-01, НТ-05)."""

from .backends import EmbeddingBackend, HashingFallbackBackend, SentenceTransformerBackend

__all__ = [
    "EmbeddingBackend",
    "HashingFallbackBackend",
    "SentenceTransformerBackend",
]
