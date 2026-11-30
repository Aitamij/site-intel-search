"""Бэкенды векторизации с поддержкой симметричных режимов passage/query (ФТ-10, НТ-05)."""

from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from site_search_common.embeddings import compute_deterministic_embedding

EmbedMode = Literal["passage", "query"]


@runtime_checkable
class EmbeddingBackend(Protocol):
    """Единый интерфейс модели векторизации для замены без переработки остальных модулей (НТ-05)."""

    model_name: str
    dimension: int

    def encode(self, texts: list[str], mode: EmbedMode = "passage") -> list[list[float]]: ...


class SentenceTransformerBackend:
    """Продакшен-бэкенд на базе sentence-transformers (BAAI/bge-m3, intfloat/multilingual-e5-large)."""

    def __init__(self, model_name: str = "intfloat/multilingual-e5-large", device: str = "cpu") -> None:
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self._model = SentenceTransformer(model_name, device=device)
        self.dimension = int(self._model.get_sentence_embedding_dimension())

    def _apply_prefix(self, texts: list[str], mode: EmbedMode) -> list[str]:
        # Семейство E5 требует явных префиксов 'query: ' и 'passage: ' для симметрии
        if "e5" in self.model_name.lower():
            prefix = "query: " if mode == "query" else "passage: "
            return [f"{prefix}{t}" for t in texts]
        return texts

    def encode(self, texts: list[str], mode: EmbedMode = "passage") -> list[list[float]]:
        if not texts:
            return []
        prepared = self._apply_prefix(texts, mode)
        vectors = self._model.encode(prepared, normalize_embeddings=True)
        return [v.tolist() for v in vectors]


class HashingFallbackBackend:
    """Лёгкий детерминированный бэкенд для локального запуска и CI без загрузки весов нейросети."""

    def __init__(self, dimension: int = 256, model_name: str = "local-hashing-fallback") -> None:
        self.model_name = model_name
        self.dimension = dimension

    def encode(self, texts: list[str], mode: EmbedMode = "passage") -> list[list[float]]:
        return [compute_deterministic_embedding(t, dim=self.dimension) for t in texts]
