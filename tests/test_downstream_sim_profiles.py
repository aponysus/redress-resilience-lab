import pytest
from fastapi.testclient import TestClient

from rrlab.downstream_sim.main import app


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        test_client.post("/admin/reset")
        yield test_client


def test_rate_limit_profile_and_reset(client: TestClient) -> None:
    response = client.post(
        "/admin/profile",
        json={
            "name": "rate_limit",
            "retry_after_mode": "seconds",
            "retry_after_seconds": 7,
        },
    )
    assert response.status_code == 200

    first = client.post("/work", json={"payload": "demo"})
    assert first.status_code == 429
    assert first.headers.get("Retry-After") == "7"

    second = client.post("/work", json={"payload": "demo"})
    assert second.status_code == 429

    third = client.post("/work", json={"payload": "demo"})
    assert third.status_code == 200

    reset = client.post("/admin/reset")
    assert reset.status_code == 200

    after_reset = client.post("/work", json={"payload": "demo"})
    assert after_reset.status_code == 429

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "rrlab_downstream_requests_total" in metrics.text


def test_fail_first_n_then_ok(client: TestClient) -> None:
    response = client.post(
        "/admin/profile",
        json={
            "name": "fail_first_n_then_ok",
            "fail_first_n": 2,
        },
    )
    assert response.status_code == 200

    first = client.post("/work", json={"payload": "demo"})
    assert first.status_code == 500

    second = client.post("/work", json={"payload": "demo"})
    assert second.status_code == 500

    third = client.post("/work", json={"payload": "demo"})
    assert third.status_code == 200
