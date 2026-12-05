import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from app.monitor import Monitor
from tests.test_monitor import Echo


async def _no_sleep(_):
    return None


def build(responses):
    def handler(request):
        status, body = responses[request.url.host.split(".")[0]]
        return httpx.Response(status, json=body)

    monitor = Monitor(
        [Echo(h) for h in responses],
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        sleep=_no_sleep,
        retry_attempts=1,
    )
    return TestClient(create_app(monitor))


def test_healthz_does_not_call_integrations():
    client = build({"a": (500, {})})
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert client.app.state.monitor.summary()[0]["checks"] == 0


def test_readyz_200_when_all_up():
    r = build({"a": (200, {"msg": "ok"}), "b": (200, {"msg": "ok"})}).get("/readyz")
    assert r.status_code == 200
    assert r.json() == {"ready": True, "down": []}


def test_readyz_503_lists_down_integrations():
    r = build({"a": (200, {"msg": "ok"}), "b": (503, {})}).get("/readyz")
    assert r.status_code == 503
    assert r.json() == {"ready": False, "down": ["b"]}


def test_status_json_shape():
    r = build({"a": (200, {"msg": "ok"}), "b": (500, {})}).get("/api/status?refresh=true")
    body = r.json()
    assert r.status_code == 200
    assert body["healthy"] == 1 and body["total"] == 2
    names = {c["connector"]: c for c in body["connectors"]}
    assert names["a"]["last"]["ok"] is True
    assert names["b"]["recent_failures"]


def test_metrics_endpoint_is_prometheus_text():
    client = build({"a": (200, {"msg": "ok"})})
    client.get("/api/status")
    r = client.get("/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert 'ihm_probes_total{connector="a",outcome="success"} 1' in r.text


def test_dashboard_served():
    r = build({"a": (200, {"msg": "ok"})}).get("/")
    assert r.status_code == 200
    assert "Integration Health Monitor" in r.text
