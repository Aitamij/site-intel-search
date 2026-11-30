FROM python:3.12-slim

WORKDIR /app

COPY libs/ ./libs/
COPY services/indexer/ ./services/indexer/
COPY services/embedder/ ./services/embedder/

RUN pip install --no-cache-dir \
    fastapi \
    "uvicorn[standard]" \
    pydantic \
    ./services/embedder

ENV PYTHONPATH="/app/libs/common:/app/services/indexer:/app/services/embedder"

EXPOSE 8001
CMD ["uvicorn", "embedder_service.app:app", "--host", "0.0.0.0", "--port", "8001"]
