import asyncio
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ProfileName = Literal[
    "ok",
    "rate_limit",
    "rate_limit_window",
    "flaky_500",
    "timeout",
    "disconnect",
    "permanent_400",
    "auth_401",
    "unknown_520",
    "fail_first_n_then_ok",
]

RetryAfterMode = Literal["seconds", "http_date"]


class BehaviorProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ProfileName = "ok"
    fail_first_n: int = Field(default=0, ge=0)
    retry_after_mode: RetryAfterMode = "seconds"
    retry_after_seconds: int = Field(default=7, ge=0)
    timeout_seconds: float = Field(default=6.0, ge=0)
    status_code: int = Field(default=500, ge=100, le=599)


class BehaviorState(BaseModel):
    profile: BehaviorProfile
    requests_seen: int
    profile_requests: dict[str, int]


_state_lock: asyncio.Lock | None = None
_profile = BehaviorProfile()
_requests_seen = 0
_profile_requests: dict[str, int] = {}
_profile_set_at = datetime.now(timezone.utc)


def _get_lock() -> asyncio.Lock:
    global _state_lock
    if _state_lock is None:
        _state_lock = asyncio.Lock()
    return _state_lock


def _build_state_snapshot() -> BehaviorState:
    return BehaviorState(
        profile=_profile.model_copy(),
        requests_seen=_requests_seen,
        profile_requests=dict(_profile_requests),
    )


async def get_state() -> BehaviorState:
    async with _get_lock():
        return _build_state_snapshot()


async def set_profile(profile: BehaviorProfile) -> BehaviorState:
    global _profile
    global _profile_set_at
    async with _get_lock():
        _profile = profile
        _profile_requests[profile.name] = 0
        _profile_set_at = datetime.now(timezone.utc)
        return _build_state_snapshot()


async def reset_state() -> BehaviorState:
    global _requests_seen
    global _profile_set_at
    async with _get_lock():
        _requests_seen = 0
        for name in list(_profile_requests.keys()):
            _profile_requests[name] = 0
        _profile_set_at = datetime.now(timezone.utc)
        return _build_state_snapshot()


async def record_work_request() -> tuple[BehaviorProfile, int, int, datetime]:
    global _requests_seen
    async with _get_lock():
        _requests_seen += 1
        profile = _profile
        profile_count = _profile_requests.get(profile.name, 0) + 1
        _profile_requests[profile.name] = profile_count
        return profile.model_copy(), _requests_seen, profile_count, _profile_set_at
