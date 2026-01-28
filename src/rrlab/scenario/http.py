import os

import httpx


class HttpError(RuntimeError):
    pass


_CLIENT = httpx.Client(timeout=float(os.getenv("RRLAB_SCENARIO_HTTP_TIMEOUT_S", "120")))


def post_json(url: str, body: dict) -> object:
    try:
        response = _CLIENT.post(url, json=body)
    except httpx.TimeoutException as exc:
        raise HttpError(
            "Request timed out. Set RRLAB_SCENARIO_HTTP_TIMEOUT_S to increase the limit."
        ) from exc
    except httpx.RequestError as exc:
        raise HttpError(f"Request failed for {url}: {exc}") from exc
    return _parse_json(response, url)


def post_json_allow_error(url: str, body: dict) -> tuple[int, object]:
    try:
        response = _CLIENT.post(url, json=body)
    except httpx.TimeoutException as exc:
        raise HttpError(
            "Request timed out. Set RRLAB_SCENARIO_HTTP_TIMEOUT_S to increase the limit."
        ) from exc
    except httpx.RequestError as exc:
        raise HttpError(f"Request failed for {url}: {exc}") from exc
    try:
        payload = response.json()
    except ValueError as exc:
        raise HttpError(f"Invalid JSON from {url}") from exc
    return response.status_code, payload


def get_json(url: str) -> object:
    try:
        response = _CLIENT.get(url)
    except httpx.TimeoutException as exc:
        raise HttpError(
            "Request timed out. Set RRLAB_SCENARIO_HTTP_TIMEOUT_S to increase the limit."
        ) from exc
    except httpx.RequestError as exc:
        raise HttpError(f"Request failed for {url}: {exc}") from exc
    return _parse_json(response, url)


def get_text(url: str) -> str:
    try:
        response = _CLIENT.get(url)
    except httpx.TimeoutException as exc:
        raise HttpError(
            "Request timed out. Set RRLAB_SCENARIO_HTTP_TIMEOUT_S to increase the limit."
        ) from exc
    except httpx.RequestError as exc:
        raise HttpError(f"Request failed for {url}: {exc}") from exc
    if response.status_code >= 400:
        raise HttpError(f"HTTP {response.status_code} from {url}")
    return response.text


def _parse_json(response: httpx.Response, url: str) -> object:
    if response.status_code >= 400:
        raise HttpError(f"HTTP {response.status_code} from {url}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise HttpError(f"Invalid JSON from {url}") from exc
    return payload
