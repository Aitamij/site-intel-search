"""Тесты гибридного поиска (BM25 + k-NN + RRF) и серверной пост-фильтрации (ФТ-12, ФТ-13, ФТ-16, НТ-06)."""

from __future__ import annotations

from site_indexer.embed_client import LocalHashingEmbeddingClient
from site_search_api.post_filter import ResponsePostFilter
from site_search_common.opensearch_client import InMemorySearchBackend
from site_search_common.schemas import ChunkRecord, DocumentFormat, SearchHit


def test_hybrid_search_russian_morphology_semantics_and_typos():
    backend = InMemorySearchBackend()
    embedder = LocalHashingEmbeddingClient(dim=256)
    index_name = "site_hybrid_test"

    records = [
        ChunkRecord(
            chunk_id="c_family",
            site_id="s1",
            source_id="src_family",
            url="https://digital.gov74.ru/support/family",
            title="Меры социальной поддержки семей с детьми",
            source_format=DocumentFormat.HTML,
            text="Единовременные и ежемесячные пособия семьям с детьми, областной материнский капитал.",
        ),
        ChunkRecord(
            chunk_id="c_pension",
            site_id="s1",
            source_id="src_pension",
            url="https://digital.gov74.ru/support/pensioners",
            title="Транспортные льготы для пенсионеров области",
            source_format=DocumentFormat.HTML,
            text="Порядок оформления льготного проезда и компенсаций для пенсионеров региона.",
        ),
        ChunkRecord(
            chunk_id="c_anticorr",
            site_id="s1",
            source_id="src_anticorr",
            url="https://digital.gov74.ru/anticorruption",
            title="Противодействие коррупции",
            source_format=DocumentFormat.PDF,
            page_number=1,
            text="Комиссия по урегулированию конфликта интересов и прием сообщений о коррупционных фактах.",
        ),
    ]
    vecs = embedder.embed_texts([f"{r.title} {r.text}" for r in records], mode="passage")
    for rec, vec in zip(records, vecs):
        rec.embedding = vec
        backend.replace_source_chunks(index_name, rec.source_id, [rec])

    # 1. Морфология русского языка (BM25): "льготы пенсионерам" -> "пенсионеров"
    q1 = "льготы пенсионерам"
    hits1 = backend.hybrid_search(index_name, q1, embedder.embed_texts([q1], mode="query")[0])
    assert hits1 and hits1[0].source_id == "src_pension"

    # 2. Семантический поиск бытовым запросом: "появление малыша" -> "Меры социальной поддержки семей с детьми"
    q2 = "появление малыша"
    hits2 = backend.hybrid_search(index_name, q2, embedder.embed_texts([q2], mode="query")[0])
    assert hits2 and hits2[0].source_id == "src_family"

    # 3. Устойчивость к опечатке: "корупция" -> "Противодействие коррупции"
    q3 = "корупция"
    hits3 = backend.hybrid_search(index_name, q3, embedder.embed_texts([q3], mode="query")[0])
    assert hits3 and hits3[0].source_id == "src_anticorr"


def test_post_filter_blocks_hallucinated_ids_foreign_domains_and_groups_pages():
    pf = ResponsePostFilter(max_snippet_chars=200, max_sources=5)
    candidates = [
        SearchHit(
            chunk_id="ok_pdf_p2",
            site_id="site-a",
            source_id="src_pdf",
            url="https://digital.gov74.ru/docs/order.pdf",
            title="Приказ № 142-П",
            source_format=DocumentFormat.PDF,
            page_number=2,
            text="Страница 2 приказа о порядке обжалования.",
            rrf_score=0.025,
        ),
        SearchHit(
            chunk_id="ok_pdf_p1",
            site_id="site-a",
            source_id="src_pdf",
            url="https://digital.gov74.ru/docs/order.pdf",
            title="Приказ № 142-П",
            source_format=DocumentFormat.PDF,
            page_number=1,
            text="Страница 1 приказа о выплатах семьям.",
            rrf_score=0.032,
        ),
        SearchHit(
            chunk_id="bad_domain",
            site_id="site-a",
            source_id="src_evil",
            url="https://phishing.evil.ru/fake-page",
            title="Вредоносная ссылка",
            source_format=DocumentFormat.HTML,
            text="Недопустимый внешний домен.",
            rrf_score=0.040,
        ),
        SearchHit(
            chunk_id="wrong_site",
            site_id="site-b",
            source_id="src_other",
            url="https://digital.gov74.ru/other",
            title="Чужой сайт",
            source_format=DocumentFormat.HTML,
            text="Запись из другого сайта.",
            rrf_score=0.040,
        ),
    ]

    groups = pf.build_verified_sources(
        site_id="site-a",
        allowed_hosts=["digital.gov74.ru"],
        candidates=candidates,
        selected_chunk_ids=["hallucinated_id_999", "bad_domain", "wrong_site", "ok_pdf_p2", "ok_pdf_p1"],
    )

    assert len(groups) == 1
    assert groups[0].source_id == "src_pdf"
    assert groups[0].url == "https://digital.gov74.ru/docs/order.pdf"
    assert groups[0].page_numbers == [1, 2]
    assert groups[0].score == 0.032


def test_html_pages_prioritized_over_multipage_pdf_documents():
    pf = ResponsePostFilter(max_snippet_chars=200, max_sources=5, prefer_html_pages=True)
    candidates = [
        SearchHit(
            chunk_id="pdf_p1",
            site_id="site-a",
            source_id="src_pdf_1",
            url="https://ashauszn.gov74.ru/files/388p.pdf",
            title="Постановление № 388-П",
            source_format=DocumentFormat.PDF,
            page_number=1,
            text="Административный регламент выдачи удостоверения Ветеран труда.",
            rrf_score=0.030,
        ),
        SearchHit(
            chunk_id="pdf_p2",
            site_id="site-a",
            source_id="src_pdf_2",
            url="https://ashauszn.gov74.ru/files/220zo.pdf",
            title="Закон № 220-ЗО",
            source_format=DocumentFormat.PDF,
            page_number=5,
            text="Закон о звании Ветеран труда Челябинской области.",
            rrf_score=0.028,
        ),
        SearchHit(
            chunk_id="html_vt",
            site_id="site-a",
            source_id="src_html_vt",
            url="https://ashauszn.gov74.ru/ashauszn/activity/lgot/id/vt.htm",
            title='Присвоение звания "Ветеран труда" и выдача удостоверения',
            source_format=DocumentFormat.HTML,
            text="Порядок присвоения звания Ветеран труда и выдачи удостоверения.",
            rrf_score=0.025,
        ),
    ]

    groups = pf.build_verified_sources(
        site_id="site-a",
        allowed_hosts=["ashauszn.gov74.ru"],
        candidates=candidates,
        selected_chunk_ids=["pdf_p1", "pdf_p2", "html_vt"],
    )
    assert [g.source_id for g in groups] == ["src_html_vt", "src_pdf_1", "src_pdf_2"]
    assert groups[0].source_format == DocumentFormat.HTML
    assert groups[1].source_format == DocumentFormat.PDF

    # Проверка передачи max_chunks_per_source и html_boost в hybrid_search -> fuse_rrf
    backend = InMemorySearchBackend()
    embedder = LocalHashingEmbeddingClient(dim=128)
    idx = "site_cap_and_boost"
    pdf_chunks = [
        ChunkRecord(
            chunk_id=f"pdf_chunk_{i}",
            site_id="site-a",
            source_id="src_big_pdf",
            url="https://ashauszn.gov74.ru/files/388p.pdf",
            title="Постановление № 388-П Ветеран труда",
            source_format=DocumentFormat.PDF,
            page_number=i,
            chunk_index=i - 1,
            text="Административный регламент присвоения звания Ветеран труда и выдачи удостоверения.",
        )
        for i in range(1, 6)
    ]
    html_chunk = ChunkRecord(
        chunk_id="html_chunk_1",
        site_id="site-a",
        source_id="src_html_page",
        url="https://ashauszn.gov74.ru/ashauszn/activity/lgot/id/vt.htm",
        title="Присвоение звания Ветеран труда и выдача удостоверения",
        source_format=DocumentFormat.HTML,
        text="Порядок присвоения звания Ветеран труда и выдачи удостоверения.",
    )
    all_recs = pdf_chunks + [html_chunk]
    vecs = embedder.embed_texts([f"{r.title} {r.text}" for r in all_recs], mode="passage")
    for rec, vec in zip(all_recs, vecs):
        rec.embedding = vec
    backend.replace_source_chunks(idx, "src_big_pdf", pdf_chunks)
    backend.replace_source_chunks(idx, "src_html_page", [html_chunk])

    q = "удостоверение ветеран труда"
    q_vec = embedder.embed_texts([q], mode="query")[0]
    hits = backend.hybrid_search(
        idx,
        q,
        q_vec,
        top_k_bm25=80,
        top_k_knn=80,
        rrf_k=60,
        limit=30,
        html_boost=1.35,
        max_chunks_per_source=2,
    )
    assert hits[0].source_id == "src_html_page"
    assert sum(1 for h in hits if h.source_id == "src_big_pdf") <= 2


def test_post_filter_strips_accessibility_query_params_and_deduplicates():
    pf = ResponsePostFilter(max_snippet_chars=200, max_sources=5)
    candidates = [
        SearchHit(
            chunk_id="c_easy",
            site_id="site-a",
            source_id="src_easy",
            url="https://ashauszn.gov74.ru/ashauszn/contacts/phonenumbers.htm?easy=true",
            title="Телефонный справочник",
            source_format=DocumentFormat.HTML,
            text="Контакты отделов управления социальной защиты.",
            rrf_score=0.030,
        ),
        SearchHit(
            chunk_id="c_normal",
            site_id="site-a",
            source_id="src_normal",
            url="https://ashauszn.gov74.ru/ashauszn/contacts/phonenumbers.htm",
            title="Телефонный справочник",
            source_format=DocumentFormat.HTML,
            text="Контакты отделов управления социальной защиты населения.",
            rrf_score=0.029,
        ),
    ]

    groups = pf.build_verified_sources(
        site_id="site-a",
        allowed_hosts=["ashauszn.gov74.ru"],
        candidates=candidates,
        selected_chunk_ids=["c_easy", "c_normal"],
    )
    assert len(groups) == 1
    assert groups[0].url == "https://ashauszn.gov74.ru/ashauszn/contacts/phonenumbers.htm"
    assert "easy=" not in groups[0].url
