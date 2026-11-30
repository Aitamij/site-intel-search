"""Клиент OpenSearch и локальный движок гибридного поиска (BM25 + k-NN + RRF)."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from .schemas import ChunkRecord, DocumentFormat, SearchHit


def build_site_index_body(embedding_dim: int = 1024) -> dict[str, Any]:
    """Формирует настройки и маппинг изолированного индекса сайта OpenSearch (ФТ-10, ФТ-12)."""
    return {
        "settings": {
            "index": {
                "knn": True,
                "number_of_shards": 1,
                "number_of_replicas": 0,
            },
            "analysis": {
                "filter": {
                    "russian_stop": {
                        "type": "stop",
                        "stopwords": "_russian_",
                    },
                    "russian_stemmer": {
                        "type": "stemmer",
                        "language": "russian",
                    },
                },
                "analyzer": {
                    "russian_morphology": {
                        "type": "custom",
                        "tokenizer": "standard",
                        "filter": [
                            "lowercase",
                            "russian_stop",
                            "russian_stemmer",
                        ],
                    }
                },
            },
        },
        "mappings": {
            "properties": {
                "chunk_id": {"type": "keyword"},
                "site_id": {"type": "keyword"},
                "source_id": {"type": "keyword"},
                "url": {"type": "keyword"},
                "parent_url": {"type": "keyword"},
                "source_format": {"type": "keyword"},
                "page_number": {"type": "integer"},
                "chunk_index": {"type": "integer"},
                "is_ocr": {"type": "boolean"},
                "content_hash": {"type": "keyword"},
                "indexed_at": {"type": "date"},
                "title": {
                    "type": "text",
                    "analyzer": "russian_morphology",
                    "fields": {"keyword": {"type": "keyword", "ignore_above": 512}},
                },
                "text": {
                    "type": "text",
                    "analyzer": "russian_morphology",
                },
                "embedding": {
                    "type": "knn_vector",
                    "dimension": embedding_dim,
                    "method": {
                        "name": "hnsw",
                        "space_type": "cosinesimil",
                        "engine": "lucene",
                        "parameters": {"ef_construction": 128, "m": 16},
                    },
                },
            }
        },
    }


def _cap_chunks_per_source(hits: list[SearchHit], max_per_source: int = 2) -> list[SearchHit]:
    """Ограничивает число фрагментов одного источника в ранжированном списке, чтобы многостраничные PDF не вытесняли веб-страницы."""
    counts: dict[str, int] = {}
    capped: list[SearchHit] = []
    for hit in hits:
        cnt = counts.get(hit.source_id, 0)
        if cnt >= max_per_source:
            continue
        counts[hit.source_id] = cnt + 1
        capped.append(hit)
    return capped


def fuse_rrf(
    bm25_hits: list[SearchHit],
    knn_hits: list[SearchHit],
    rrf_k: int = 60,
    limit: int = 30,
    *,
    html_boost: float = 1.35,
    max_chunks_per_source: int = 2,
) -> list[SearchHit]:
    """Объединяет списки кандидатов BM25 и k-NN алгоритмом Reciprocal Rank Fusion с приоритетом HTML-страниц (ФТ-12)."""
    bm25_capped = _cap_chunks_per_source(bm25_hits, max_per_source=max_chunks_per_source)
    knn_capped = _cap_chunks_per_source(knn_hits, max_per_source=max_chunks_per_source)

    merged: dict[str, SearchHit] = {}
    scores: dict[str, float] = {}

    for rank, hit in enumerate(bm25_capped, start=1):
        scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (rrf_k + rank)
        merged[hit.chunk_id] = hit.model_copy()

    for rank, hit in enumerate(knn_capped, start=1):
        scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (rrf_k + rank)
        if hit.chunk_id in merged:
            merged[hit.chunk_id].vector_score = hit.vector_score
        else:
            merged[hit.chunk_id] = hit.model_copy()

    # Приоритет веб-страниц (HTML) перед вложенными документами при сопоставимой релевантности
    for chunk_id, item in merged.items():
        if item.source_format == DocumentFormat.HTML and html_boost > 1.0:
            scores[chunk_id] *= html_boost

    results: list[SearchHit] = []
    for chunk_id, score in sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:limit]:
        item = merged[chunk_id]
        item.rrf_score = round(score, 6)
        results.append(item)
    return results


@runtime_checkable
class SearchIndexBackend(Protocol):
    """Интерфейс поискового ядра для записи фрагментов и выполнения гибридного поиска."""

    def ensure_index(self, index_name: str) -> None: ...

    def replace_source_chunks(
        self, index_name: str, source_id: str, chunks: list[ChunkRecord]
    ) -> int: ...

    def delete_source(self, index_name: str, source_id: str) -> int: ...

    def delete_index(self, index_name: str) -> None: ...

    def count_chunks(self, index_name: str) -> int: ...

    def hybrid_search(
        self,
        index_name: str,
        query_text: str,
        query_vector: list[float],
        *,
        top_k_bm25: int = 80,
        top_k_knn: int = 80,
        rrf_k: int = 60,
        limit: int = 30,
        html_boost: float = 1.35,
        max_chunks_per_source: int = 2,
    ) -> list[SearchHit]: ...


class OpenSearchBackend:
    """Адаптер поискового движка OpenSearch 3.x (изолированные индексы, BM25 + k-NN + RRF)."""

    def __init__(
        self,
        url: str,
        username: str = "admin",
        password: str = "admin",
        verify_certs: bool = False,
        embedding_dim: int = 1024,
    ) -> None:
        from opensearchpy import OpenSearch

        self.embedding_dim = embedding_dim
        self.client = OpenSearch(
            hosts=[url],
            http_auth=(username, password) if username else None,
            verify_certs=verify_certs,
            ssl_show_warn=False,
            timeout=30,
        )

    def ensure_index(self, index_name: str) -> None:
        if not self.client.indices.exists(index=index_name):
            self.client.indices.create(
                index=index_name,
                body=build_site_index_body(self.embedding_dim),
            )

    def replace_source_chunks(
        self, index_name: str, source_id: str, chunks: list[ChunkRecord]
    ) -> int:
        from opensearchpy import helpers

        self.ensure_index(index_name)
        self.delete_source(index_name, source_id)
        if not chunks:
            return 0

        actions = [
            {
                "_index": index_name,
                "_id": chunk.chunk_id,
                "_source": chunk.model_dump(mode="json"),
            }
            for chunk in chunks
        ]
        success_count, _ = helpers.bulk(self.client, actions, refresh="wait_for")
        return int(success_count)

    def delete_source(self, index_name: str, source_id: str) -> int:
        if not self.client.indices.exists(index=index_name):
            return 0
        resp = self.client.delete_by_query(
            index=index_name,
            body={"query": {"term": {"source_id": source_id}}},
            refresh=True,
            conflicts="proceed",
        )
        return int(resp.get("deleted", 0))

    def delete_index(self, index_name: str) -> None:
        if self.client.indices.exists(index=index_name):
            self.client.indices.delete(index=index_name)

    def count_chunks(self, index_name: str) -> int:
        if not self.client.indices.exists(index=index_name):
            return 0
        resp = self.client.count(index=index_name)
        return int(resp.get("count", 0))

    @staticmethod
    def _doc_to_hit(
        raw_hit: dict[str, Any], *, bm25_score: float = 0.0, vector_score: float = 0.0
    ) -> SearchHit:
        src = raw_hit["_source"]
        return SearchHit(
            chunk_id=src["chunk_id"],
            site_id=src["site_id"],
            source_id=src["source_id"],
            url=src["url"],
            title=src["title"],
            source_format=DocumentFormat(src["source_format"]),
            page_number=src.get("page_number"),
            chunk_index=int(src.get("chunk_index", 0)),
            text=src["text"],
            bm25_score=bm25_score,
            vector_score=vector_score,
            parent_url=src.get("parent_url"),
        )

    def hybrid_search(
        self,
        index_name: str,
        query_text: str,
        query_vector: list[float],
        *,
        top_k_bm25: int = 80,
        top_k_knn: int = 80,
        rrf_k: int = 60,
        limit: int = 30,
        html_boost: float = 1.35,
        max_chunks_per_source: int = 2,
    ) -> list[SearchHit]:
        if not self.client.indices.exists(index=index_name):
            return []

        bm25_resp = self.client.search(
            index=index_name,
            body={
                "size": top_k_bm25,
                "_source": {"excludes": ["embedding"]},
                "query": {
                    "multi_match": {
                        "query": query_text,
                        "fields": ["title^2.0", "text"],
                        "type": "best_fields",
                    }
                },
            },
        )
        bm25_hits = [
            self._doc_to_hit(h, bm25_score=float(h.get("_score") or 0.0))
            for h in bm25_resp.get("hits", {}).get("hits", [])
        ]

        knn_hits: list[SearchHit] = []
        if query_vector:
            knn_resp = self.client.search(
                index=index_name,
                body={
                    "size": top_k_knn,
                    "_source": {"excludes": ["embedding"]},
                    "query": {
                        "knn": {
                            "embedding": {
                                "vector": query_vector,
                                "k": top_k_knn,
                            }
                        }
                    },
                },
            )
            knn_hits = [
                self._doc_to_hit(h, vector_score=float(h.get("_score") or 0.0))
                for h in knn_resp.get("hits", {}).get("hits", [])
            ]

        return fuse_rrf(
            bm25_hits,
            knn_hits,
            rrf_k=rrf_k,
            limit=limit,
            html_boost=html_boost,
            max_chunks_per_source=max_chunks_per_source,
        )


# --- Лёгкий локальный движок BM25 + Cosine + RRF для автономных тестов и локальной отладки ---

_RU_STOPWORDS = frozenset(
    {
        "и", "в", "во", "не", "что", "он", "на", "я", "с", "со", "как", "а", "то",
        "все", "она", "так", "его", "но", "да", "ты", "к", "у", "же", "вы", "за",
        "бы", "по", "только", "ее", "мне", "было", "вот", "от", "меня", "еще",
        "нет", "о", "из", "ему", "теперь", "когда", "даже", "ну", "вдруг", "ли",
        "если", "уже", "или", "ни", "быть", "был", "него", "до", "вас", "нибудь",
        "опять", "уж", "вам", "ведь", "там", "потом", "себя", "ничего", "ей",
        "может", "они", "тут", "где", "есть", "надо", "ней", "для", "мы", "тебя",
        "их", "чем", "была", "сам", "чтоб", "без", "будто", "чего", "раз", "тоже",
        "себе", "под", "будет", "ж", "тогда", "кто", "этот", "того", "потому",
        "этого", "какой", "совсем", "ним", "здесь", "этом", "один", "почти", "мой",
        "при", "про", "об", "как", "какие", "можно", "нужно",
    }
)

_RU_ENDINGS = (
    "иями", "ями", "ами", "его", "ого", "ему", "ому", "ими", "ыми", "ее", "ие",
    "ые", "ое", "ей", "ий", "ый", "ой", "ем", "им", "ым", "ом", "их", "ых",
    "ую", "юю", "ая", "яя", "ов", "ев", "ам", "ям", "ах", "ях", "ть", "ся",
    "а", "я", "о", "е", "и", "ы", "у", "ю", "ь",
)


def tokenize_russian(text: str) -> list[str]:
    """Токенизация и упрощённый стемминг русских/латинских слов для локального BM25."""
    raw_tokens = re.findall(r"[а-яёa-z0-9]+", text.lower().replace("ё", "е"))
    tokens: list[str] = []
    for tok in raw_tokens:
        if len(tok) <= 1 or tok in _RU_STOPWORDS:
            continue
        stemmed = tok
        if len(tok) > 4:
            for suf in _RU_ENDINGS:
                if tok.endswith(suf) and len(tok) - len(suf) >= 3:
                    stemmed = tok[: -len(suf)]
                    break
        tokens.append(stemmed)
    return tokens


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class InMemorySearchBackend:
    """Автономная реализация SearchIndexBackend (BM25 + косинусный поиск + RRF) с опциональной персистенцией в JSON."""

    def __init__(self, persist_path: str | Path | None = None) -> None:
        self._indices: dict[str, dict[str, ChunkRecord]] = {}
        self._persist_path = Path(persist_path) if persist_path else None
        if self._persist_path and self._persist_path.exists():
            self._load()

    def _save(self) -> None:
        if not self._persist_path:
            return
        self._persist_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            idx: {cid: rec.model_dump(mode="json") for cid, rec in docs.items()}
            for idx, docs in self._indices.items()
        }
        self._persist_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def _load(self) -> None:
        if not self._persist_path or not self._persist_path.exists():
            return
        raw = json.loads(self._persist_path.read_text(encoding="utf-8"))
        self._indices = {
            idx: {cid: ChunkRecord.model_validate(doc) for cid, doc in docs.items()}
            for idx, docs in raw.items()
        }

    def ensure_index(self, index_name: str) -> None:
        self._indices.setdefault(index_name, {})

    def replace_source_chunks(
        self, index_name: str, source_id: str, chunks: list[ChunkRecord]
    ) -> int:
        self.ensure_index(index_name)
        self.delete_source(index_name, source_id)
        for chunk in chunks:
            self._indices[index_name][chunk.chunk_id] = chunk
        self._save()
        return len(chunks)

    def delete_source(self, index_name: str, source_id: str) -> int:
        docs = self._indices.get(index_name)
        if not docs:
            return 0
        to_delete = [cid for cid, rec in docs.items() if rec.source_id == source_id]
        for cid in to_delete:
            del docs[cid]
        if to_delete:
            self._save()
        return len(to_delete)

    def delete_index(self, index_name: str) -> None:
        self._indices.pop(index_name, None)
        self._save()

    def count_chunks(self, index_name: str) -> int:
        return len(self._indices.get(index_name, {}))

    def hybrid_search(
        self,
        index_name: str,
        query_text: str,
        query_vector: list[float],
        *,
        top_k_bm25: int = 80,
        top_k_knn: int = 80,
        rrf_k: int = 60,
        limit: int = 30,
        html_boost: float = 1.35,
        max_chunks_per_source: int = 2,
    ) -> list[SearchHit]:
        docs = list(self._indices.get(index_name, {}).values())
        if not docs:
            return []

        # 1. Полнотекстовый BM25 с русской морфологией (заголовок усилен 2x)
        q_tokens = tokenize_russian(query_text)
        doc_tokens_list = [
            tokenize_russian(f"{d.title} {d.title} {d.text}") for d in docs
        ]
        n_docs = len(docs)
        avgdl = sum(len(t) for t in doc_tokens_list) / max(n_docs, 1)

        df: Counter[str] = Counter()
        for toks in doc_tokens_list:
            for t in set(toks):
                df[t] += 1

        k1, b = 1.5, 0.75
        bm25_scored: list[tuple[float, ChunkRecord]] = []
        for doc, toks in zip(docs, doc_tokens_list):
            tf = Counter(toks)
            dl = len(toks)
            score = 0.0
            for qt in q_tokens:
                freq = tf.get(qt, 0)
                if freq == 0:
                    continue
                idf = math.log(1.0 + (n_docs - df[qt] + 0.5) / (df[qt] + 0.5))
                denom = freq + k1 * (1.0 - b + b * dl / max(avgdl, 1.0))
                score += idf * (freq * (k1 + 1.0)) / denom
            if score > 0.0:
                bm25_scored.append((score, doc))

        bm25_scored.sort(key=lambda pair: pair[0], reverse=True)
        bm25_hits = [
            SearchHit(
                chunk_id=d.chunk_id,
                site_id=d.site_id,
                source_id=d.source_id,
                url=d.url,
                title=d.title,
                source_format=d.source_format,
                page_number=d.page_number,
                chunk_index=d.chunk_index,
                text=d.text,
                bm25_score=round(sc, 4),
                parent_url=d.parent_url,
            )
            for sc, d in bm25_scored[:top_k_bm25]
        ]

        # 2. Векторный поиск (косинусное сходство с порогом отсечения шума)
        knn_scored: list[tuple[float, ChunkRecord]] = []
        if query_vector:
            for doc in docs:
                sim = _cosine_similarity(query_vector, doc.embedding)
                if sim >= 0.22:
                    knn_scored.append((sim, doc))
        knn_scored.sort(key=lambda pair: pair[0], reverse=True)
        knn_hits = [
            SearchHit(
                chunk_id=d.chunk_id,
                site_id=d.site_id,
                source_id=d.source_id,
                url=d.url,
                title=d.title,
                source_format=d.source_format,
                page_number=d.page_number,
                chunk_index=d.chunk_index,
                text=d.text,
                vector_score=round(sc, 4),
                parent_url=d.parent_url,
            )
            for sc, d in knn_scored[:top_k_knn]
        ]

        return fuse_rrf(
            bm25_hits,
            knn_hits,
            rrf_k=rrf_k,
            limit=limit,
            html_boost=html_boost,
            max_chunks_per_source=max_chunks_per_source,
        )


def create_search_backend(
    opensearch_url: str,
    *,
    username: str = "admin",
    password: str = "admin",
    verify_certs: bool = False,
    embedding_dim: int = 1024,
    persist_path: str | Path | None = None,
) -> SearchIndexBackend:
    """Фабрика поискового ядра (OpenSearch или локальный InMemorySearchBackend)."""
    if opensearch_url.startswith("memory://"):
        path_part = opensearch_url.removeprefix("memory://").strip()
        return InMemorySearchBackend(persist_path=path_part or persist_path)
    return OpenSearchBackend(
        url=opensearch_url,
        username=username,
        password=password,
        verify_certs=verify_certs,
        embedding_dim=embedding_dim,
    )
