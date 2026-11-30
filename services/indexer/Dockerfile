FROM python:3.12-slim

# Установка локального CPU OCR (Tesseract rus+eng) и конвертера устаревшего .doc (antiword/libreoffice)
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-rus \
    tesseract-ocr-eng \
    antiword \
    libxml2 \
    libxslt1.1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml ./
COPY libs/ ./libs/
COPY services/doc_extractor/ ./services/doc_extractor/
COPY services/indexer/ ./services/indexer/

RUN pip install --no-cache-dir \
    ./libs/common \
    ./services/doc_extractor \
    ./services/indexer \
    psycopg[binary]

ENV PYTHONPATH="/app/libs/common:/app/services/doc_extractor:/app/services/indexer"

CMD ["python", "-m", "site_indexer.worker"]
