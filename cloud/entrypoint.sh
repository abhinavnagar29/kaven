#!/bin/sh
set -e
export PATH="/app/.venv/bin:$PATH"
echo "Waiting for the database..."
for i in $(seq 60); do
    python -c "import psycopg,os; psycopg.connect(os.environ['DB_DSN']).close()" 2>/dev/null && break
    sleep 1
done
echo "Running migrations..."
python -m alembic upgrade head || true
echo "Starting TRAVO..."
exec python -m uvicorn api.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'
