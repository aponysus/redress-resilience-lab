#!/usr/bin/env bash
set -euo pipefail

attempts=${RRLAB_MIGRATE_ATTEMPTS:-60}
sleep_s=${RRLAB_MIGRATE_SLEEP_S:-2}

for attempt in $(seq 1 "$attempts"); do
  if docker compose exec -T dispatcher-api alembic upgrade head >/dev/null 2>&1; then
    echo "Migrations applied."
    exit 0
  fi
  echo "Waiting for database to be ready for migrations (${attempt}/${attempts})..."
  sleep "$sleep_s"
done

echo "Failed to run migrations after ${attempts} attempts." >&2

docker compose exec -T dispatcher-api alembic upgrade head
