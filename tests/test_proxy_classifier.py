from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
from redress import ErrorClass

from rrlab.proxy_api.classify import classify_result, parse_retry_after


def test_parse_retry_after_seconds() -> None:
    assert parse_retry_after("7") == 7.0


def test_parse_retry_after_float_seconds() -> None:
    assert parse_retry_after("2.5") == 2.5


def test_parse_retry_after_http_date() -> None:
    target = datetime.now(timezone.utc) + timedelta(seconds=60)
    header = format_datetime(target, usegmt=True)
    value = parse_retry_after(header)
    assert value is not None
    assert 50.0 <= value <= 60.0


def test_parse_retry_after_invalid() -> None:
    assert parse_retry_after("not-a-date") is None


def test_classify_result_server_error() -> None:
    response = httpx.Response(500)
    assert classify_result(response) == ErrorClass.SERVER_ERROR
