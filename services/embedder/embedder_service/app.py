"""FastAPI-приложение локального сервиса векторизации."""

from __future__ import annotations

import os
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel, Field

from .backends import EmbeddingBackend, HashingFallbackBackend, SentenceTransformerBackend


class EmbedRequest(BaseModel):
    texts: list[str] = Field(..., min_length=1, max_length=256)
    mode: Literal["passage", "query"] = Field(default="passage")


class EmbedResponse(BaseModel):
    model: str
    dimension: int
    embeddings: list[list[float]]


def create_embedder_app(backend: EmbeddingBackend | None = None) -> FastAPI:
    app = FastAPI(
        title="Site Intel Search — Embedding Service",
        version="0.2.0",
    )

    if backend is None:
        backend_kind = os.getenv("EMBEDDING_BACKEND", "hashing").lower()
        model_name = os.getenv("EMBEDDING_MODEL_NAME", "intfloat/multilingual-e5-large")
        dim = int(os.getenv("EMBEDDING_DIM", "256"))
        if backend_kind == "sentence_transformers":
            device = os.getenv("EMBEDDING_DEVICE", "cpu")
            backend = SentenceTransformerBackend(model_name=model_name, device=device)
        else:
            backend = HashingFallbackBackend(dimension=dim, model_name=model_name)

    app.state.backend = backend

    @app.get("/health")
    def health() -> dict[str, object]:
        b: EmbeddingBackend = app.state.backend
        return {"status": "ok", "model": b.model_name, "dimension": b.dimension}

    @app.post("/v1/embeddings", response_model=EmbedResponse)
    def embed(req: EmbedRequest) -> EmbedResponse:
        b: EmbeddingBackend = app.state.backend
        vectors = b.encode(req.texts, mode=req.mode)
        return EmbedResponse(model=b.model_name, dimension=b.dimension, embeddings=vectors)

    return app


app = create_embedder_app()
