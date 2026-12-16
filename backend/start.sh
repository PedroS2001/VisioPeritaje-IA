#!/bin/sh
set -e

if [ "${RUN_MIGRATIONS_ON_STARTUP:-false}" = "true" ]; then
  echo "Ejecutando migraciones Alembic..."
  alembic upgrade head
fi

if [ "${RUN_SEED_ON_STARTUP:-false}" = "true" ]; then
  echo "Ejecutando seed idempotente..."
  python -m app.seeds.seed_data
fi

exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${PORT:-8000}" \
  --proxy-headers \
  --forwarded-allow-ips="*"
