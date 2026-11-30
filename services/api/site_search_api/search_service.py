"""Оркестратор диалога и гибридного поиска для публичного API чат-виджета (ФТ-12..ФТ-17)."""

from __future__ import annotations

import logging
import time

from site_search_common.config import AppSettings
from site_search_common.models import Site
from site_search_common.opensearch_client import SearchIndexBackend
from site_indexer.embed_client import EmbeddingClient

from .api_schemas import ChatMessageResponse, VerifiedSourceItem
from .llm_agent import DialogAgent
from .post_filter import ResponsePostFilter
from .sessions import SessionStore

logger = logging.getLogger(__name__)


class ChatOrchestrationService:
    """Координирует обработку реплики посетителя: Redis -> LLM -> OpenSearch RRF -> PostFilter."""

    EMPTY_RESULTS_MESSAGE = (
        "По вашему запросу не найдено подходящих материалов на сайте. "
        "Попробуйте переформулировать вопрос или указать более конкретные детали "
        "(название раздела, документа или жизненной ситуации)."
    )
    TECHNICAL_ERROR_MESSAGE = (
        "Произошла временная техническая ошибка при обработке поискового запроса. "
        "Пожалуйста, повторите попытку немного позже."
    )

    def __init__(
        self,
        *,
        settings: AppSettings,
        session_store: SessionStore,
        dialog_agent: DialogAgent,
        embedding_client: EmbeddingClient,
        search_backend: SearchIndexBackend,
        post_filter: ResponsePostFilter | None = None,
    ) -> None:
        self.settings = settings
        self.session_store = session_store
        self.dialog_agent = dialog_agent
        self.embedding_client = embedding_client
        self.search_backend = search_backend
        self.post_filter = post_filter or ResponsePostFilter(
            max_sources=settings.search_max_sources_in_response
        )

    def handle_message(
        self,
        *,
        site: Site,
        session_id: str,
        user_message: str,
    ) -> ChatMessageResponse:
        """Выполняет полный цикл обработки сообщения и возвращает верифицированный ответ."""
        started = time.perf_counter()
        try:
            session = self.session_store.get_session(site.id, session_id)
            decision = self.dialog_agent.analyze_intent(
                site_name=site.name,
                user_message=user_message,
                session=session,
            )

            # Ветка 1: запрос неоднозначен -> возвращаем уточняющий вопрос (ВИ-06, ФТ-14)
            if decision.action != "search":
                question = decision.clarification_question or (
                    "Уточните, пожалуйста, какую именно информацию или документ вы ищете на сайте."
                )
                session.append_turn("user", user_message)
                session.append_turn("assistant", question)
                session.pending_clarification = True
                session.clarification_count += 1
                self.session_store.save_session(session)

                return ChatMessageResponse(
                    response_type="clarification",
                    session_id=session_id,
                    message=question,
                    sources=[],
                    elapsed_ms=int((time.perf_counter() - started) * 1000),
                )

            # Ветка 2: запрос понятен -> симметричная векторизация + гибридный поиск (BM25 + kNN + RRF)
            query_text = (decision.search_query or user_message).strip()
            query_vectors = self.embedding_client.embed_texts([query_text], mode="query")
            query_vector = query_vectors[0] if query_vectors else []

            candidates = self.search_backend.hybrid_search(
                site.index_name,
                query_text=query_text,
                query_vector=query_vector,
                top_k_bm25=self.settings.search_top_k_bm25,
                top_k_knn=self.settings.search_top_k_knn,
                rrf_k=self.settings.search_rrf_k,
                limit=self.settings.search_candidate_limit,
                html_boost=self.settings.search_html_priority_boost,
                max_chunks_per_source=self.settings.search_max_chunks_per_source,
            )

            # Формальная проверка наличия кандидатов и порога RRF (без лишнего вызова LLM)
            filtered_candidates = [
                c for c in candidates if c.rrf_score >= self.settings.search_min_rrf_score
            ]
            if not filtered_candidates:
                session.append_turn("user", user_message)
                session.append_turn("assistant", self.EMPTY_RESULTS_MESSAGE)
                session.pending_clarification = False
                session.last_query = query_text
                self.session_store.save_session(session)
                return ChatMessageResponse(
                    response_type="empty",
                    session_id=session_id,
                    message=self.EMPTY_RESULTS_MESSAGE,
                    query_used=query_text,
                    sources=[],
                    elapsed_ms=int((time.perf_counter() - started) * 1000),
                )

            # Семантическая оценка кандидатов агентом: агент возвращает ТОЛЬКО идентификаторы (ФТ-16)
            selection = self.dialog_agent.select_relevant_candidates(
                user_query=query_text,
                candidates=filtered_candidates,
            )

            # Обязательная серверная пост-фильтрация и сборка выдачи строго из индекса (ФТ-16, НТ-06)
            verified_groups = self.post_filter.build_verified_sources(
                site_id=site.id,
                allowed_hosts=list(site.allowed_hosts),
                candidates=filtered_candidates,
                selected_chunk_ids=selection.selected_chunk_ids,
            )

            if not verified_groups:
                session.append_turn("user", user_message)
                session.append_turn("assistant", self.EMPTY_RESULTS_MESSAGE)
                session.pending_clarification = False
                session.last_query = query_text
                self.session_store.save_session(session)
                return ChatMessageResponse(
                    response_type="empty",
                    session_id=session_id,
                    message=self.EMPTY_RESULTS_MESSAGE,
                    query_used=query_text,
                    sources=[],
                    elapsed_ms=int((time.perf_counter() - started) * 1000),
                )

            summary = f"Найдены официальные материалы на сайте ({len(verified_groups)}):"
            session.append_turn("user", user_message)
            session.append_turn("assistant", summary)
            session.pending_clarification = False
            session.last_query = query_text
            session.clarification_count = 0
            self.session_store.save_session(session)

            return ChatMessageResponse(
                response_type="results",
                session_id=session_id,
                message=summary,
                query_used=query_text,
                sources=[
                    VerifiedSourceItem(
                        source_id=g.source_id,
                        title=g.title,
                        url=g.url,
                        source_format=g.source_format,
                        page_numbers=g.page_numbers,
                        snippet=g.snippet,
                        score=g.score,
                    )
                    for g in verified_groups
                ],
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )
        except Exception:
            logger.exception("Техническая ошибка обработки запроса виджета (site=%s)", site.id)
            return ChatMessageResponse(
                response_type="error",
                session_id=session_id,
                message=self.TECHNICAL_ERROR_MESSAGE,
                sources=[],
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )
