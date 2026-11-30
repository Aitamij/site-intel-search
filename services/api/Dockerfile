FROM python:3.12-slim

WORKDIR /app

COPY libs/ ./libs/
COPY services/doc_extractor/ ./services/doc_extractor/
COPY services/indexer/ ./services/indexer/
COPY services/api/ ./services/api/
COPY frontend/ ./frontend/
COPY demo-site/ ./demo-site/

RUN pip install --no-cache-dir \
    ./libs/common \
    ./services/doc_extractor \
    ./services/indexer \
    ./services/api \
    psycopg[binary]

ENV PYTHONPATH="/app/libs/common:/app/services/doc_extractor:/app/services/indexer:/app/services/api"

EXPOSE 8000
CMD ["uvicorn", "site_search_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
