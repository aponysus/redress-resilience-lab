import asyncio
import math
import time
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from typing import Any

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse, StreamingResponse

from rrlab.downstream_sim.behavior import (
    BehaviorProfile,
    get_state,
    record_work_request,
    reset_state,
    set_profile,
)
from rrlab.downstream_sim.metrics import record_downstream_request

router = APIRouter()


@router.get("/admin/profile")
async def read_profile() -> dict[str, Any]:
    state = await get_state()
    return state.model_dump()


@router.post("/admin/profile")
async def write_profile(profile: BehaviorProfile) -> dict[str, Any]:
    state = await set_profile(profile)
    return state.model_dump()


@router.post("/admin/reset")
async def reset_profile_state() -> dict[str, Any]:
    state = await reset_state()
    return state.model_dump()


@router.post("/work")
async def work(payload: dict[str, Any] | None = None) -> Response:
    del payload
    start = time.perf_counter()
    profile, _total_count, profile_count, profile_set_at = await record_work_request()
    status_code = 500

    try:
        response = await _build_work_response(profile, profile_count, profile_set_at)
        status_code = response.status_code
        return response
    finally:
        duration_s = time.perf_counter() - start
        record_downstream_request(profile.name, "work", status_code, duration_s)


@router.get("/health")
async def health() -> dict[str, Any]:
    return {"ok": True, "service": "downstream-sim"}


def _retry_after_value(profile: BehaviorProfile, *, deadline: datetime | None = None) -> str:
    if profile.retry_after_mode == "http_date":
        target = deadline or (
            datetime.now(timezone.utc) + timedelta(seconds=profile.retry_after_seconds)
        )
        return format_datetime(target, usegmt=True)
    if deadline is None:
        return str(profile.retry_after_seconds)
    remaining_s = (deadline - datetime.now(timezone.utc)).total_seconds()
    if remaining_s <= 0:
        return "0"
    return str(int(math.ceil(remaining_s)))


async def _build_work_response(
    profile: BehaviorProfile, profile_count: int, profile_set_at: datetime
):
    if profile.name == "ok":
        return JSONResponse({"ok": True, "profile": profile.name}, status_code=200)

    if profile.name == "rate_limit":
        if profile_count <= 2:
            headers = {"Retry-After": _retry_after_value(profile)}
            return JSONResponse(
                {"ok": False, "profile": profile.name},
                status_code=429,
                headers=headers,
            )
        return JSONResponse({"ok": True, "profile": profile.name}, status_code=200)

    if profile.name == "rate_limit_window":
        deadline = profile_set_at + timedelta(seconds=profile.retry_after_seconds)
        if datetime.now(timezone.utc) < deadline:
            headers = {"Retry-After": _retry_after_value(profile, deadline=deadline)}
            return JSONResponse(
                {"ok": False, "profile": profile.name},
                status_code=429,
                headers=headers,
            )
        return JSONResponse({"ok": True, "profile": profile.name}, status_code=200)

    if profile.name == "flaky_500":
        if profile_count % 2 == 1:
            return JSONResponse(
                {"ok": False, "profile": profile.name},
                status_code=profile.status_code,
            )
        return JSONResponse({"ok": True, "profile": profile.name}, status_code=200)

    if profile.name == "timeout":
        await asyncio.sleep(profile.timeout_seconds)
        return JSONResponse(
            {"ok": False, "profile": profile.name},
            status_code=504,
        )

    if profile.name == "disconnect":
        return StreamingResponse(
            _disconnect_stream(),
            status_code=200,
            media_type="text/plain",
        )

    if profile.name == "permanent_400":
        return JSONResponse(
            {"ok": False, "profile": profile.name},
            status_code=400,
        )

    if profile.name == "auth_401":
        return JSONResponse(
            {"ok": False, "profile": profile.name},
            status_code=401,
        )

    if profile.name == "unknown_520":
        return JSONResponse(
            {"ok": False, "profile": profile.name},
            status_code=520,
        )

    if profile.name == "fail_first_n_then_ok":
        if profile_count <= profile.fail_first_n:
            return JSONResponse(
                {"ok": False, "profile": profile.name},
                status_code=500,
            )
        return JSONResponse({"ok": True, "profile": profile.name}, status_code=200)

    return JSONResponse(
        {"ok": False, "profile": profile.name},
        status_code=500,
    )


async def _disconnect_stream():
    yield b"partial"
    await asyncio.sleep(0.01)
    raise ConnectionResetError("simulated disconnect")
