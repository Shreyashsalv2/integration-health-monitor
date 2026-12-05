import pytest

from app.reliability import CircuitBreaker, retry_async


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_breaker_starts_closed_and_allows_requests():
    breaker = CircuitBreaker(failure_threshold=3, reset_timeout=30, clock=FakeClock())
    assert breaker.state == "closed"
    assert breaker.allow_request()


def test_breaker_opens_after_threshold_failures():
    breaker = CircuitBreaker(failure_threshold=3, reset_timeout=30, clock=FakeClock())
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state == "closed"
    breaker.record_failure()
    assert breaker.state == "open"
    assert not breaker.allow_request()


def test_success_resets_failure_count():
    breaker = CircuitBreaker(failure_threshold=2, reset_timeout=30, clock=FakeClock())
    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()
    assert breaker.state == "closed"


def test_breaker_goes_half_open_after_reset_timeout():
    clock = FakeClock()
    breaker = CircuitBreaker(failure_threshold=1, reset_timeout=30, clock=clock)
    breaker.record_failure()
    assert breaker.state == "open"
    clock.now += 29.9
    assert breaker.state == "open"
    clock.now += 0.2
    assert breaker.state == "half_open"
    assert breaker.allow_request()


def test_half_open_success_closes_breaker():
    clock = FakeClock()
    breaker = CircuitBreaker(failure_threshold=1, reset_timeout=10, clock=clock)
    breaker.record_failure()
    clock.now += 11
    breaker.record_success()
    assert breaker.state == "closed"


def test_half_open_failure_reopens_immediately():
    clock = FakeClock()
    breaker = CircuitBreaker(failure_threshold=5, reset_timeout=10, clock=clock)
    for _ in range(5):
        breaker.record_failure()
    clock.now += 11
    assert breaker.state == "half_open"
    breaker.record_failure()
    assert breaker.state == "open"
    clock.now += 5
    assert breaker.state == "open"


def test_breaker_rejects_bad_config():
    with pytest.raises(ValueError):
        CircuitBreaker(failure_threshold=0)
    with pytest.raises(ValueError):
        CircuitBreaker(reset_timeout=-1)


async def _no_sleep(_seconds):
    return None


@pytest.mark.anyio
async def test_retry_returns_first_success():
    calls = []

    async def fn():
        calls.append(1)
        return "ok"

    result, attempts = await retry_async(fn, attempts=3, sleep=_no_sleep)
    assert result == "ok"
    assert attempts == 1
    assert len(calls) == 1


@pytest.mark.anyio
async def test_retry_recovers_after_transient_failures():
    calls = []

    async def fn():
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError("flaky")
        return "ok"

    result, attempts = await retry_async(fn, attempts=3, sleep=_no_sleep)
    assert result == "ok"
    assert attempts == 3


@pytest.mark.anyio
async def test_retry_raises_last_error_when_exhausted():
    async def fn():
        raise ConnectionError("down")

    with pytest.raises(ConnectionError, match="down"):
        await retry_async(fn, attempts=2, sleep=_no_sleep)


@pytest.mark.anyio
async def test_retry_uses_exponential_backoff_capped_at_max():
    delays = []

    async def record_sleep(seconds):
        delays.append(seconds)

    async def fn():
        raise TimeoutError()

    with pytest.raises(TimeoutError):
        await retry_async(fn, attempts=5, base_delay=0.5, max_delay=1.5, sleep=record_sleep)
    assert delays == [0.5, 1.0, 1.5, 1.5]


@pytest.mark.anyio
async def test_retry_does_not_retry_unlisted_errors():
    calls = []

    async def fn():
        calls.append(1)
        raise ValueError("bad payload")

    with pytest.raises(ValueError):
        await retry_async(fn, attempts=3, retry_on=(ConnectionError,), sleep=_no_sleep)
    assert len(calls) == 1
