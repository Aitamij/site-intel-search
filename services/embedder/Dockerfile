FROM python:3.12-slim

WORKDIR /app

COPY libs/common/ ./libs/common/
COPY services/embedder/ ./services/embedder/

RUN pip install --no-cache-dir \
    fastapi \
    "uvicorn[standard]" \
    pydantic \
    ./libs/common \
    ./services/embedder

ENV PYTHONPATH="/app/libs/common:/app/services/embedder"

EXPOSE 8001
CMD ["uvicorn", "embedder_service.app:app", "--host", "0.0.0.0", "--port", "8001"]
