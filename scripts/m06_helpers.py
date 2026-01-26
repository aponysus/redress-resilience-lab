#!/usr/bin/env python3
import argparse
import json
import sys
import time
import urllib.request
from urllib.error import HTTPError, URLError


def _load_json(raw: str):
    if not raw.strip():
        raise SystemExit("empty JSON payload")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        print("invalid JSON:", file=sys.stderr)
        print(raw, file=sys.stderr)
        raise SystemExit(str(exc)) from exc


def _fetch_json(url: str):
    try:
        with urllib.request.urlopen(url) as resp:
            raw = resp.read().decode("utf-8")
    except HTTPError as exc:
        body = exc.read().decode("utf-8") if exc.fp else ""
        print(f"HTTP {exc.code} from {url}", file=sys.stderr)
        if body.strip():
            print(body, file=sys.stderr)
        raise SystemExit(1) from exc
    except URLError as exc:
        print(f"Request failed for {url}: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    return _load_json(raw)


def check_health(args: argparse.Namespace) -> int:
    raw = sys.stdin.read()
    data = _load_json(raw)
    expected = args.expected_service
    if data.get("service") != expected:
        print(f"unexpected health service (expected {expected})", file=sys.stderr)
        print(data, file=sys.stderr)
        return 1
    if not data.get("ok"):
        print("health ok=false", file=sys.stderr)
        print(data, file=sys.stderr)
        return 1
    return 0


def parse_event_id(_args: argparse.Namespace) -> int:
    raw = sys.stdin.read()
    payload = _load_json(raw)
    event_id = payload.get("id") if isinstance(payload, dict) else None
    if not event_id:
        print("dispatcher ingest missing id field:", file=sys.stderr)
        print(payload, file=sys.stderr)
        return 1
    print(event_id)
    return 0


def assert_attempts_min(args: argparse.Namespace) -> int:
    raw = sys.stdin.read()
    payload = _load_json(raw)
    if not isinstance(payload, list):
        print("expected attempts list", file=sys.stderr)
        print(payload, file=sys.stderr)
        return 1
    count = len(payload)
    if count < args.min_count:
        print(f"expected at least {args.min_count} attempts, got {count}", file=sys.stderr)
        return 1
    print(count)
    return 0


def assert_attempts_empty(_args: argparse.Namespace) -> int:
    raw = sys.stdin.read()
    payload = _load_json(raw)
    if not isinstance(payload, list):
        print("expected attempts list", file=sys.stderr)
        print(payload, file=sys.stderr)
        return 1
    if payload:
        print("expected no attempts", file=sys.stderr)
        print(payload, file=sys.stderr)
        return 1
    return 0


def wait_for_attempts(args: argparse.Namespace) -> int:
    base = args.dispatcher_url.rstrip("/")
    event_id = args.event_id
    deadline = time.time() + args.timeout
    interval = args.poll_interval

    while time.time() < deadline:
        payload = _fetch_json(f"{base}/events/{event_id}/attempts")
        if not isinstance(payload, list):
            print("expected attempts list", file=sys.stderr)
            print(payload, file=sys.stderr)
            return 1
        count = len(payload)
        print(f"attempts={count}", file=sys.stderr)
        if count >= args.min_count:
            print(count)
            return 0
        time.sleep(interval)

    print("timed out waiting for attempts", file=sys.stderr)
    return 1


def assert_requeue_reset(_args: argparse.Namespace) -> int:
    raw = sys.stdin.read()
    payload = _load_json(raw)
    if not isinstance(payload, dict):
        print("expected event payload", file=sys.stderr)
        print(payload, file=sys.stderr)
        return 1

    expected_none_fields = [
        "next_attempt_at",
        "last_attempt_at",
        "last_error_class",
        "last_error_summary",
        "terminal_stop_reason",
        "lease_owner",
        "lease_expires_at",
    ]

    if payload.get("status") != "PENDING":
        print("expected status=PENDING", file=sys.stderr)
        print(payload, file=sys.stderr)
        return 1
    if payload.get("attempt_count") != 0:
        print("expected attempt_count=0", file=sys.stderr)
        print(payload, file=sys.stderr)
        return 1

    for field in expected_none_fields:
        if payload.get(field) is not None:
            print(f"expected {field}=null", file=sys.stderr)
            print(payload, file=sys.stderr)
            return 1

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Helpers for M06 attempts/timeline demo")
    subparsers = parser.add_subparsers(dest="command", required=True)

    health = subparsers.add_parser("check-health")
    health.add_argument("--expected-service", required=True)
    health.set_defaults(func=check_health)

    parse_id = subparsers.add_parser("parse-event-id")
    parse_id.set_defaults(func=parse_event_id)

    wait_attempts = subparsers.add_parser("wait-for-attempts")
    wait_attempts.add_argument("--dispatcher-url", required=True)
    wait_attempts.add_argument("--event-id", required=True)
    wait_attempts.add_argument("--min-count", type=int, required=True)
    wait_attempts.add_argument("--poll-interval", type=float, default=1.0)
    wait_attempts.add_argument("--timeout", type=float, default=60.0)
    wait_attempts.set_defaults(func=wait_for_attempts)

    attempts_min = subparsers.add_parser("assert-attempts-min")
    attempts_min.add_argument("--min-count", type=int, required=True)
    attempts_min.set_defaults(func=assert_attempts_min)

    attempts_empty = subparsers.add_parser("assert-attempts-empty")
    attempts_empty.set_defaults(func=assert_attempts_empty)

    requeue = subparsers.add_parser("assert-requeue-reset")
    requeue.set_defaults(func=assert_requeue_reset)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
