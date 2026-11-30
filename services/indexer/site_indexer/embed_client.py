"""Клиент сервиса векторизации с обеспечением симметрии индексации и поиска (ФТ-10, НТ-05)."""

from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

import httpx

from site_search_common.embeddings import compute_deterministic_embedding

EmbedMode = Literal["passage", "query"]


@runtime_checkable
class EmbeddingClient(Protocol):
    """Единый интерфейс получения векторов для фрагментов и поисковых запросов."""

    def embed_texts(self, texts: list[str], mode: EmbedMode = "passage") -> list[list[float]]: ...


class LocalHashingEmbeddingClient:
    """Локальный клиент векторизации для автономных тестов и запуска без GPU."""

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim

    def embed_texts(self, texts: list[str], mode: EmbedMode = "passage") -> list[list[float]]:
        return [compute_deterministic_embedding(t, dim=self.dim) for t in texts]


class HttpEmbeddingClient:
    """HTTP-клиент локального сервиса векторизации (POST /v1/embeddings)."""

    def __init__(
        self,
        base_url: str,
        *,
        batch_size: int = 32,
        timeout_seconds: float = 60.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.batch_size = batch_size
        self.timeout_seconds = timeout_seconds

    def embed_texts(self, texts: list[str], mode: EmbedMode = "passage") -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        with httpx.Client(timeout=self.timeout_seconds) as client:
            for start in range(0, len(texts), self.batch_size):
                batch = texts[start : start + self.batch_size]
                resp = client.post(
                    f"{self.base_url}/v1/embeddings",
                    json={"texts": batch, "mode": mode},
                )
                resp.raise_for_status()
                payload = resp.json()
                vectors.extend(payload["embeddings"])
        return vectors


def create_embedding_client(embedder_url: str, embedding_dim: int = 256) -> EmbeddingClient:
    """Фабрика клиента векторизации."""
    if embedder_url.startswith("local://"):
        return LocalHashingEmbeddingClient(dim=embedding_dim)
    return HttpEmbeddingClient(base_url=embedder_url)
