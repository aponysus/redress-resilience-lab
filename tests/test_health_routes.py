import pytest
from fastapi.testclient import TestClient

from rrlab.dispatcher_api.main import app as dispatcher_app
from rrlab.downstream_sim.main import app as downstream_app
from rrlab.proxy_api.main import app as proxy_app


@pytest.mark.parametrize(
    ("app", "service_name"),
    [
        (downstream_app, "downstream-sim"),
        (proxy_app, "proxy-api"),
        (dispatcher_app, "dispatcher-api"),
    ],
)
def test_health_routes(app, service_name: str) -> None:
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "service": service_name}
