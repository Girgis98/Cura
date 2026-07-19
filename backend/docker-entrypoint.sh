#!/bin/sh
set -eu

if [ "${CURA_RUN_MIGRATIONS:-true}" = "true" ]; then
  /app/.venv/bin/alembic upgrade head
fi

if [ "$#" -gt 0 ]; then
  exec /app/.venv/bin/python -m app.cli "$@"
fi

/app/.venv/bin/python -m app.cli seed-demo-users
/app/.venv/bin/python -m app.cli warn-runtime-status
exec /app/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log
