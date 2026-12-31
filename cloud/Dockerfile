# TRAVO cloud build (ADR 048): the site, its data, trips and research, with Groq as the model.
# The sandbox, terminal, computer-control and the C++ engine are NOT built here -- those are laptop-only.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

# poppler + tesseract let the server read PDFs/images a user uploads; the rest stays on the laptop.
RUN apt-get update && apt-get install -y --no-install-recommends \
        poppler-utils tesseract-ocr ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/app/.venv PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --no-dev --frozen || uv sync --no-dev
COPY . .
RUN chmod +x cloud/entrypoint.sh
EXPOSE 8000
CMD ["cloud/entrypoint.sh"]
