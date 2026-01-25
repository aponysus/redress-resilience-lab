from rrlab.dispatcher_api.main import app as dispatcher_app
from rrlab.downstream_sim.main import app as downstream_app
from rrlab.proxy_api.main import app as proxy_app


def test_apps_import() -> None:
    assert dispatcher_app is not None
    assert downstream_app is not None
    assert proxy_app is not None
