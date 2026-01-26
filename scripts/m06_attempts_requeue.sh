#!/usr/bin/env bash
set -euo pipefail

DOWNSTREAM_URL=${DOWNSTREAM_URL:-http://localhost:8082}
DISPATCHER_URL=${DISPATCHER_URL:-http://localhost:8080}
FAIL_FIRST_N=${FAIL_FIRST_N:-2}
POLL_INTERVAL=${POLL_INTERVAL:-1}
POLL_TIMEOUT_SECONDS=${POLL_TIMEOUT_SECONDS:-60}
HEALTH_TIMEOUT_SECONDS=${HEALTH_TIMEOUT_SECONDS:-60}
PYTHON=${PYTHON:-python}
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HELPERS_PY=${HELPERS_PY:-${SCRIPT_DIR}/m06_helpers.py}

if [[ "${1:-}" == "--help" ]]; then
  cat <<'USAGE'
Usage: scripts/m06_attempts_requeue.sh

Env vars:
  DOWNSTREAM_URL           (default http://localhost:8082)
  DISPATCHER_URL           (default http://localhost:8080)
  FAIL_FIRST_N             (default 2)
  POLL_INTERVAL            (default 1)
  POLL_TIMEOUT_SECONDS     (default 60)
  HEALTH_TIMEOUT_SECONDS   (default 60)
  PYTHON                   (default python)
  HELPERS_PY               (default scripts/m06_helpers.py)
USAGE
  exit 0
fi

log() {
  printf '%s\n' "$*"
}

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "Missing required command: $1" >&2
    exit 1
  fi
}

require_cmd curl
require_cmd docker
require_cmd "$PYTHON"
if [[ ! -x "${HELPERS_PY}" ]]; then
  echo "Missing helper script: ${HELPERS_PY}" >&2
  exit 1
fi

request() {
  local method=$1
  local url=$2
  local body=${3:-}
  local response
  if [[ -n "${body}" ]]; then
    response=$(curl -sS -w $'\n%{http_code}' -X "${method}" \
      -H 'Content-Type: application/json' \
      -d "${body}" \
      "${url}") || {
        echo "curl failed for ${method} ${url}" >&2
        exit 1
      }
  else
    response=$(curl -sS -w $'\n%{http_code}' -X "${method}" "${url}") || {
      echo "curl failed for ${method} ${url}" >&2
      exit 1
    }
  fi
  local payload=${response%$'\n'*}
  local status=${response##*$'\n'}
  if [[ "${status}" != "200" ]]; then
    echo "HTTP ${status} from ${url}" >&2
    if [[ -n "${payload}" ]]; then
      echo "${payload}" >&2
    fi
    exit 1
  fi
  printf '%s' "${payload}"
}

check_health() {
  local base=$1
  local expected_service=$2
  request GET "${base}/health" | "$PYTHON" "$HELPERS_PY" check-health \
    --expected-service "${expected_service}"
}

wait_for_health() {
  local base=$1
  local expected_service=$2
  local deadline=$((SECONDS + HEALTH_TIMEOUT_SECONDS))

  while ((SECONDS < deadline)); do
    local response payload status
    response=$(curl -sS -w $'\n%{http_code}' "${base}/health" || true)
    payload=${response%$'\n'*}
    status=${response##*$'\n'}
    if [[ "${status}" == "200" ]]; then
      if printf '%s' "${payload}" | "$PYTHON" "$HELPERS_PY" check-health \
        --expected-service "${expected_service}" >/dev/null; then
        return 0
      fi
    fi
    sleep "${POLL_INTERVAL}"
  done

  echo "Timed out waiting for ${expected_service} health." >&2
  return 1
}

run_migrations() {
  local attempts=10
  local i=1
  while ((i <= attempts)); do
    if docker compose exec -T dispatcher-api alembic upgrade head; then
      return 0
    fi
    sleep 2
    ((i++))
  done
  echo "Failed to run migrations after ${attempts} attempts." >&2
  return 1
}

log "Building and starting services..."
docker compose up -d --build postgres downstream-sim dispatcher-api worker

log "Running database migrations..."
run_migrations

MIN_ATTEMPTS=$((FAIL_FIRST_N + 1))

log "Checking downstream health..."
wait_for_health "${DOWNSTREAM_URL}" "downstream-sim"

log "Checking dispatcher health..."
wait_for_health "${DISPATCHER_URL}" "dispatcher-api"

log "Setting downstream profile: fail_first_n_then_ok (fail_first_n=${FAIL_FIRST_N})"
request POST "${DOWNSTREAM_URL}/admin/profile" \
  "{\"name\":\"fail_first_n_then_ok\",\"fail_first_n\":${FAIL_FIRST_N}}" \
  >/dev/null

log "Ingesting event via dispatcher..."
EVENT_BODY=$(request POST "${DISPATCHER_URL}/events" \
  '{"source":"demo","destination":"default","payload":{"demo":"m06"}}')

EVENT_ID=$(printf '%s' "${EVENT_BODY}" | "$PYTHON" "$HELPERS_PY" parse-event-id)
log "Event id: ${EVENT_ID}"

log "Waiting for attempts (>= ${MIN_ATTEMPTS})..."
"$PYTHON" "$HELPERS_PY" wait-for-attempts \
  --dispatcher-url "${DISPATCHER_URL}" \
  --event-id "${EVENT_ID}" \
  --min-count "${MIN_ATTEMPTS}" \
  --poll-interval "${POLL_INTERVAL}" \
  --timeout "${POLL_TIMEOUT_SECONDS}" \
  >/dev/null

ATTEMPTS_PAYLOAD=$(request GET "${DISPATCHER_URL}/events/${EVENT_ID}/attempts")
printf '%s' "${ATTEMPTS_PAYLOAD}" | "$PYTHON" "$HELPERS_PY" assert-attempts-min \
  --min-count "${MIN_ATTEMPTS}" \
  >/dev/null

TIMELINE_PAYLOAD=$(request GET "${DISPATCHER_URL}/events/${EVENT_ID}/timeline")
printf '%s' "${TIMELINE_PAYLOAD}" | "$PYTHON" "$HELPERS_PY" assert-attempts-min \
  --min-count "${MIN_ATTEMPTS}" \
  >/dev/null

log "Requeueing event..."
REQUEUE_PAYLOAD=$(request POST "${DISPATCHER_URL}/events/${EVENT_ID}/requeue")
printf '%s' "${REQUEUE_PAYLOAD}" | "$PYTHON" "$HELPERS_PY" assert-requeue-reset

ATTEMPTS_AFTER=$(request GET "${DISPATCHER_URL}/events/${EVENT_ID}/attempts")
printf '%s' "${ATTEMPTS_AFTER}" | "$PYTHON" "$HELPERS_PY" assert-attempts-empty

log "M06 attempts/timeline/requeue verification complete."
