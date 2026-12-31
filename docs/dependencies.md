# Dependency register

Every dependency, why it exists, its licence, and how to replace it. Add a row before adding a dependency.

| Dependency | Purpose | Licence | Replace with |
| --- | --- | --- | --- |
| Qwen3.5 4B / 2B (weights) | Language model | Apache 2.0 | Any GGUF model via `brain/models.yaml` |
| llama.cpp (llama-server) | Local inference | MIT | vLLM or another server behind `ModelProvider` |
| PostgreSQL | All storage | PostgreSQL Licence | No plan to replace |
| pgvector (Docker image `pgvector/pgvector`) | Vector search inside PostgreSQL | PostgreSQL Licence | Other Postgres vector extension |
| Docker Desktop | Runs PostgreSQL on Windows | Docker subscription terms (check current terms for personal/education use) | Native PostgreSQL install, or Ubuntu |
| Python 3.12 | Backend and ML language | PSF | none planned |
| uv | Python and package manager, lockfile | MIT / Apache 2.0 | pip + venv |
| FastAPI, Starlette, Uvicorn | HTTP API | MIT / BSD | Any ASGI framework |
| Pydantic, pydantic-settings | Validation, config | MIT | none planned |
| httpx | HTTP client to the model server | BSD | Any HTTP client |
| SQLAlchemy, Alembic | Database access and migrations | MIT | none planned |
| psycopg | PostgreSQL driver | LGPL-3.0 | asyncpg |
| PyYAML | Model registry file | MIT | TOML |
| pytest, pytest-asyncio | Tests | MIT / Apache 2.0 | none planned |

Not used, on purpose: Redis, message brokers, Kubernetes, LangChain/LangGraph (re-evaluate in Phase 3), any vendor AI SDK.
