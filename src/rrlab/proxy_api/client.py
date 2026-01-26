from typing import Any

import httpx

from rrlab.common.config import load_settings

_settings = load_settings()
_client = httpx.Client(base_url=_settings.downstream_base_url, timeout=10.0)


def post_work(payload: dict[str, Any]) -> httpx.Response:
    return _client.post("/work", json=payload)


def set_profile(profile: dict[str, Any]) -> httpx.Response:
    return _client.post("/admin/profile", json=profile)
