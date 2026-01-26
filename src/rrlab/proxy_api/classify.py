from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx
from redress import Classification, ErrorClass

MAX_RETRY_AFTER_S = 3600


def parse_retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None

    if text.isdigit():
        seconds = int(text)
    else:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
        if parsed is None:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        delta = (parsed - datetime.now(timezone.utc)).total_seconds()
        seconds = int(delta) if delta > 0 else 0

    return float(min(max(seconds, 0), MAX_RETRY_AFTER_S))


def classify_result(response: httpx.Response) -> ErrorClass | Classification | None:
    status = response.status_code
    if 200 <= status < 300:
        return None
    if status == 429:
        retry_after_s = parse_retry_after(response.headers.get("Retry-After"))
        if retry_after_s is not None:
            return Classification(ErrorClass.RATE_LIMIT, retry_after_s=retry_after_s)
        return ErrorClass.RATE_LIMIT
    if status == 408:
        return ErrorClass.TRANSIENT
    if 500 <= status < 600:
        return ErrorClass.SERVER_ERROR
    if 400 <= status < 500:
        return ErrorClass.PERMANENT
    return ErrorClass.UNKNOWN


def classify_exception(exc: BaseException) -> ErrorClass | Classification:
    if isinstance(exc, httpx.RequestError):
        return ErrorClass.TRANSIENT
    return ErrorClass.UNKNOWN
