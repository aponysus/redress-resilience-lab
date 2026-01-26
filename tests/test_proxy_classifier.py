from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

from rrlab.proxy_api.classify import parse_retry_after


def test_parse_retry_after_seconds() -> None:
    assert parse_retry_after("7") == 7.0


def test_parse_retry_after_http_date() -> None:
    target = datetime.now(timezone.utc) + timedelta(seconds=60)
    header = format_datetime(target, usegmt=True)
    value = parse_retry_after(header)
    assert value is not None
    assert 50.0 <= value <= 60.0


def test_parse_retry_after_invalid() -> None:
    assert parse_retry_after("not-a-date") is None
