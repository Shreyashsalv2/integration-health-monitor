import httpx
import pytest

from app.connectors import Connector
from app.monitor import Monitor


class Echo(Connector):
    def __init__(self, name):
        self.name = name
        self.label = name
        self.url = f"https://{name}.example/api"

    def validate(self, data):
        return data["msg"]


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


async def no_sleep(_):
    return None


def make_monitor(responses, connectors=None, **kw):
    """responses: dict host -> list of (status, json) or Exception, consumed in order."""
    calls = {}

    def handler(request):
        host = request.url.host.split(".")[0]
        calls[host] = calls.get(host, 0) + 1
        queue = responses[host]
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        status, body = item
        return httpx.Response(status, json=body)

    clock = kw.pop("clock", Clock())
    monitor = Monitor(
        connectors or [Echo(h) for h in responses],
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        clock=clock,
        wall_clock=clock,
        sleep=no_sleep,
        **kw,
    )
    return monitor, calls, clock


@pytest.mark.anyio
async def test_healthy_connector_succeeds_first_try():
    monitor, calls, _ = make_monitor({"a": [(200, {"msg": "fine"})]})
    [result] = await monitor.check_all()
    assert result.ok and result.outcome == "success"
    assert result.attempts == 1 and result.detail == "fine"
    assert calls["a"] == 1


@pytest.mark.anyio
async def test_transient_5xx_is_retried_then_succeeds():
    monitor, calls, _ = make_monitor({"a": [(503, {}), (502, {}), (200, {"msg": "back"})]})
    [result] = await monitor.check_all()
    assert result.ok and result.attempts == 3
    assert calls["a"] == 3


@pytest.mark.anyio
async def test_network_error_is_retried():
    monitor, calls, _ = make_monitor({"a": [httpx.ConnectError("refused"), (200, {"msg": "ok"})]})
    [result] = await monitor.check_all()
    assert result.ok and result.attempts == 2
    assert calls["a"] == 2
    assert calls["a"] == 2


@pytest.mark.anyio
async def test_4xx_and_bad_payload_are_not_retried():
    monitor, calls, _ = make_monitor({"a": [(404, {})], "b": [(200, {"nope": 1})]})
    results = {r.connector: r for r in await monitor.check_all()}
    assert not results["a"].ok and results["a"].attempts == 1
    assert not results["b"].ok and "InvalidPayload" in results["b"].detail
    assert calls == {"a": 1, "b": 1}


@pytest.mark.anyio
async def test_breaker_opens_and_short_circuits_calls():
    monitor, calls, _ = make_monitor(
        {"a": [(500, {})]}, failure_threshold=2, reset_timeout=60, retry_attempts=1, cache_ttl=0
    )
    await monitor.check_all()
    await monitor.check_all()
    assert monitor.breakers["a"].state == "open"
    assert calls["a"] == 2
    [result] = await monitor.check_all()
    assert result.outcome == "short_circuited" and result.attempts == 0
    assert calls["a"] == 2  # no network call while open


@pytest.mark.anyio
async def test_breaker_half_open_trial_recovers():
    monitor, _, clock = make_monitor(
        {"a": [(500, {}), (200, {"msg": "recovered"})]},
        failure_threshold=1,
        reset_timeout=30,
        retry_attempts=1,
        cache_ttl=0,
    )
    await monitor.check_all()
    assert monitor.breakers["a"].state == "open"
    clock.now += 31
    [result] = await monitor.check_all()
    assert result.ok and monitor.breakers["a"].state == "closed"


@pytest.mark.anyio
async def test_one_failing_connector_does_not_affect_others():
    monitor, _, _ = make_monitor({"a": [(500, {})], "b": [(200, {"msg": "ok"})]}, retry_attempts=1)
    results = {r.connector: r for r in await monitor.check_all()}
    assert not results["a"].ok and results["b"].ok


@pytest.mark.anyio
async def test_results_are_cached_within_ttl():
    monitor, calls, clock = make_monitor({"a": [(200, {"msg": "ok"})]}, cache_ttl=15)
    await monitor.check_all()
    clock.now += 10
    await monitor.check_all()
    assert calls["a"] == 1
    await monitor.check_all(force=True)
    assert calls["a"] == 2
    clock.now += 16
    await monitor.check_all()
    assert calls["a"] == 3


@pytest.mark.anyio
async def test_summary_reports_success_rate_and_recent_failures():
    monitor, _, _ = make_monitor(
        {"a": [(200, {"msg": "ok"}), (404, {}), (200, {"msg": "ok"}), (200, {"msg": "ok"})]},
        cache_ttl=0,
        retry_attempts=1,
    )
    for _ in range(4):
        await monitor.check_all()
    [row] = monitor.summary()
    assert row["checks"] == 4
    assert row["success_rate"] == 0.75
    assert len(row["recent_failures"]) == 1


@pytest.mark.anyio
async def test_history_is_bounded():
    monitor, _, _ = make_monitor({"a": [(200, {"msg": "ok"})]}, cache_ttl=0, history_size=3)
    for _ in range(5):
        await monitor.check_all()
    assert len(monitor.history["a"]) == 3


@pytest.mark.anyio
async def test_metrics_are_recorded():
    monitor, _, _ = make_monitor({"a": [(200, {"msg": "ok"})]})
    await monitor.check_all()
    text = monitor.metrics.render()
    assert 'ihm_probes_total{connector="a",outcome="success"} 1' in text
    assert 'ihm_circuit_breaker_state{connector="a"} 0' in text
