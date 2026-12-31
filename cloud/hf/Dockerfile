# Hugging Face Docker Space for TRAVO (ADR 048/051). Builds from the public Kaven repo.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils tesseract-ocr git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN git clone --depth 1 https://github.com/abhinavnagar29/kaven.git .
ENV UV_PROJECT_ENVIRONMENT=/app/.venv PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PORT=7860 TRAVO_DATA_DIR=/tmp/travo
RUN uv sync --no-dev --frozen || uv sync --no-dev
RUN mkdir -p /tmp/travo && chmod 777 /tmp/travo
EXPOSE 7860
CMD ["sh","-c","mkdir -p $TRAVO_DATA_DIR; /app/.venv/bin/python -m alembic upgrade head || true; exec /app/.venv/bin/python -m uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers --forwarded-allow-ips='*'"]
