#!/usr/bin/env bash
set -euo pipefail

DOWNSTREAM_URL=${DOWNSTREAM_URL:-http://localhost:8082}
DISPATCHER_URL=${DISPATCHER_URL:-http://localhost:8080}
WORKER_SERVICE=${WORKER_SERVICE:-worker}
RETRY_AFTER_SECONDS=${RETRY_AFTER_SECONDS:-7}
WAIT_SLOP_SECONDS=${WAIT_SLOP_SECONDS:-1}
POLL_INTERVAL=${POLL_INTERVAL:-1}
POLL_TIMEOUT_SECONDS=${POLL_TIMEOUT_SECONDS:-60}
SWITCH_TO_OK=${SWITCH_TO_OK:-1}
PYTHON=${PYTHON:-python}
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HELPERS_PY=${HELPERS_PY:-${SCRIPT_DIR}/m05_helpers.py}

if [[ "${1:-}" == "--help" ]]; then
  cat <<'USAGE'
Usage: scripts/m05_defer_crashproof.sh

Env vars:
  DOWNSTREAM_URL           (default http://localhost:8082)
  DISPATCHER_URL           (default http://localhost:8080)
  WORKER_SERVICE           (default worker)
  RETRY_AFTER_SECONDS      (default 7)
  WAIT_SLOP_SECONDS        (default 1)
  POLL_INTERVAL            (default 1)
  POLL_TIMEOUT_SECONDS     (default 60)
  SWITCH_TO_OK             (default 1)
  PYTHON                   (default python)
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
  REQUEST_STATUS="${status}"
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

log "Checking downstream health..."
check_health "${DOWNSTREAM_URL}" "downstream-sim"

log "Checking dispatcher health..."
check_health "${DISPATCHER_URL}" "dispatcher-api"

log "Resetting downstream state..."
request POST "${DOWNSTREAM_URL}/admin/reset" >/dev/null

log "Setting downstream profile: rate_limit (Retry-After=${RETRY_AFTER_SECONDS}s)"
request POST "${DOWNSTREAM_URL}/admin/profile" \
  "{\"name\":\"rate_limit\",\"retry_after_mode\":\"seconds\",\"retry_after_seconds\":${RETRY_AFTER_SECONDS}}" \
  >/dev/null

log "Ingesting event via dispatcher..."
EVENT_BODY=$(request POST "${DISPATCHER_URL}/events" \
  '{"source":"demo","destination":"default","payload":{"demo":"m05"}}')

EVENT_BODY_STRIPPED=$(printf '%s' "${EVENT_BODY}" | tr -d '\r')
if [[ -z "${EVENT_BODY_STRIPPED//[[:space:]]/}" ]]; then
  echo "Empty response from dispatcher ingest (status ${REQUEST_STATUS})." >&2
  curl -i -X POST "${DISPATCHER_URL}/events" \
    -H 'Content-Type: application/json' \
    -d '{"source":"demo","destination":"default","payload":{"demo":"m05"}}' >&2 || true
  exit 1
fi

EVENT_ID=$(
  printf '%s' "${EVENT_BODY_STRIPPED}" | "$PYTHON" "$HELPERS_PY" parse-event-id
)

if [[ -z "${EVENT_ID}" ]]; then
  echo "Failed to parse event id." >&2
  exit 1
fi

log "Event id: ${EVENT_ID}"

log "Waiting for event to reach SCHEDULED..."
SCHEDULED_LINE=$(
  "$PYTHON" "$HELPERS_PY" wait-for-scheduled \
    --dispatcher-url "${DISPATCHER_URL}" \
    --event-id "${EVENT_ID}" \
    --poll-interval "${POLL_INTERVAL}" \
    --timeout "${POLL_TIMEOUT_SECONDS}"
)

IFS=$'\t' read -r scheduled_status scheduled_attempt next_attempt_at <<<"${SCHEDULED_LINE}"

if [[ "${scheduled_status}" != "SCHEDULED" || -z "${next_attempt_at}" ]]; then
  echo "Event did not reach SCHEDULED state." >&2
  exit 1
fi

log "Stopping worker..."
docker compose stop "${WORKER_SERVICE}" >/dev/null

log "Waiting until after next_attempt_at (${next_attempt_at})..."
"$PYTHON" "$HELPERS_PY" wait-until-after \
  --timestamp "${next_attempt_at}" \
  --slop "${WAIT_SLOP_SECONDS}"

log "Confirming no retry occurred while worker stopped..."
"$PYTHON" "$HELPERS_PY" verify-no-retry \
  --dispatcher-url "${DISPATCHER_URL}" \
  --event-id "${EVENT_ID}" \
  --expected-attempt "${scheduled_attempt}"

if [[ "${SWITCH_TO_OK}" != "0" ]]; then
  log "Switching downstream to ok for deterministic delivery..."
  request POST "${DOWNSTREAM_URL}/admin/profile" '{"name":"ok"}' >/dev/null
fi

log "Starting worker..."
docker compose start "${WORKER_SERVICE}" >/dev/null

log "Waiting for delivery..."
FINAL_LINE=$(
  "$PYTHON" "$HELPERS_PY" wait-for-delivery \
    --dispatcher-url "${DISPATCHER_URL}" \
    --event-id "${EVENT_ID}" \
    --poll-interval "${POLL_INTERVAL}" \
    --timeout "${POLL_TIMEOUT_SECONDS}"
)

IFS=$'\t' read -r final_status final_attempt final_last_attempt final_next_attempt <<<"${FINAL_LINE}"

log "Final status: ${final_status} (attempts=${final_attempt})"
log "Event URL: ${DISPATCHER_URL}/events/${EVENT_ID}"

if [[ "${final_status}" != "DELIVERED" ]]; then
  echo "Event did not deliver successfully." >&2
  exit 1
fi

log "M05 defer-crashproof demo complete."
