#!/usr/bin/env python3
import argparse
import json
import sys
import time
import urllib.request
from datetime import datetime, timezone


def _load_json(raw: str) -> dict:
    if not raw.strip():
        raise SystemExit("empty JSON payload")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        print("invalid JSON:", file=sys.stderr)
        print(raw, file=sys.stderr)
        raise SystemExit(str(exc)) from exc


def _fetch_json(url: str) -> dict:
    with urllib.request.urlopen(url) as resp:
        raw = resp.read().decode("utf-8")
    return _load_json(raw)


def _parse_iso8601(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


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


def parse_event_id(args: argparse.Namespace) -> int:
    raw = sys.stdin.read()
    payload = _load_json(raw)
    event_id = payload.get("id")
    if not event_id:
        print("dispatcher ingest missing id field:", file=sys.stderr)
        print(payload, file=sys.stderr)
        return 1
    print(event_id)
    return 0


def wait_for_scheduled(args: argparse.Namespace) -> int:
    base = args.dispatcher_url.rstrip("/")
    interval = args.poll_interval
    deadline = time.time() + args.timeout
    event_id = args.event_id

    while time.time() < deadline:
        data = _fetch_json(f"{base}/events/{event_id}")
        status = data.get("status")
        attempt = data.get("attempt_count")
        next_attempt_at = data.get("next_attempt_at")
        print(
            f"status={status} attempt={attempt} next_attempt_at={next_attempt_at}",
            file=sys.stderr,
        )
        if status == "SCHEDULED" and next_attempt_at:
            print(f"{status}\t{attempt}\t{next_attempt_at}")
            return 0
        time.sleep(interval)

    print("timed out waiting for scheduled event", file=sys.stderr)
    return 1


def wait_until_after(args: argparse.Namespace) -> int:
    next_dt = _parse_iso8601(args.timestamp)
    sleep_s = (next_dt - datetime.now(timezone.utc)).total_seconds() + args.slop
    if sleep_s > 0:
        time.sleep(sleep_s)
    return 0


def verify_no_retry(args: argparse.Namespace) -> int:
    base = args.dispatcher_url.rstrip("/")
    data = _fetch_json(f"{base}/events/{args.event_id}")
    status = data.get("status")
    attempt = data.get("attempt_count")
    if status != "SCHEDULED":
        print(f"expected SCHEDULED, got {status}", file=sys.stderr)
        return 1
    if attempt != args.expected_attempt:
        print("attempt_count changed while worker stopped", file=sys.stderr)
        return 1
    return 0


def wait_for_delivery(args: argparse.Namespace) -> int:
    base = args.dispatcher_url.rstrip("/")
    interval = args.poll_interval
    deadline = time.time() + args.timeout
    event_id = args.event_id

    while time.time() < deadline:
        data = _fetch_json(f"{base}/events/{event_id}")
        status = data.get("status")
        attempt = data.get("attempt_count")
        last_attempt_at = data.get("last_attempt_at")
        next_attempt_at = data.get("next_attempt_at")
        print(
            "status={status} attempt={attempt} last_attempt_at={last_attempt_at} "
            "next_attempt_at={next_attempt_at}".format(
                status=status,
                attempt=attempt,
                last_attempt_at=last_attempt_at,
                next_attempt_at=next_attempt_at,
            ),
            file=sys.stderr,
        )
        if status in {"DELIVERED", "FAILED"}:
            print(f"{status}\t{attempt}\t{last_attempt_at or ''}\t{next_attempt_at or ''}")
            return 0
        time.sleep(interval)

    print("timed out waiting for delivery", file=sys.stderr)
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Helpers for M05 defer-crashproof demo")
    subparsers = parser.add_subparsers(dest="command", required=True)

    health = subparsers.add_parser("check-health")
    health.add_argument("--expected-service", required=True)
    health.set_defaults(func=check_health)

    parse_id = subparsers.add_parser("parse-event-id")
    parse_id.set_defaults(func=parse_event_id)

    scheduled = subparsers.add_parser("wait-for-scheduled")
    scheduled.add_argument("--dispatcher-url", required=True)
    scheduled.add_argument("--event-id", required=True)
    scheduled.add_argument("--poll-interval", type=float, default=1.0)
    scheduled.add_argument("--timeout", type=float, default=60.0)
    scheduled.set_defaults(func=wait_for_scheduled)

    wait_after = subparsers.add_parser("wait-until-after")
    wait_after.add_argument("--timestamp", required=True)
    wait_after.add_argument("--slop", type=float, default=1.0)
    wait_after.set_defaults(func=wait_until_after)

    verify = subparsers.add_parser("verify-no-retry")
    verify.add_argument("--dispatcher-url", required=True)
    verify.add_argument("--event-id", required=True)
    verify.add_argument("--expected-attempt", type=int, required=True)
    verify.set_defaults(func=verify_no_retry)

    delivery = subparsers.add_parser("wait-for-delivery")
    delivery.add_argument("--dispatcher-url", required=True)
    delivery.add_argument("--event-id", required=True)
    delivery.add_argument("--poll-interval", type=float, default=1.0)
    delivery.add_argument("--timeout", type=float, default=60.0)
    delivery.set_defaults(func=wait_for_delivery)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
