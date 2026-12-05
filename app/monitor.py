"""Runs every connector through retry + circuit breaker and keeps recent results."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass

import httpx

from .connectors import Connector
from .metrics import Metrics
from .reliability import CircuitBreaker, retry_async

# Network trouble and 5xx are worth retrying; a bad payload or 4xx is not.
RETRYABLE = (httpx.TransportError, httpx.TimeoutException)


class RetryableStatus(Exception):
    pass


@dataclass
class CheckResult:
    connector: str
    ok: bool
    outcome: str  # success | failure | short_circuited
    latency_ms: float | None
    attempts: int
    detail: str
    breaker_state: str
    checked_at: float


class Monitor:
    def __init__(
        self,
        connectors: list[Connector],
        client_factory: Callable[[], httpx.AsyncClient] | None = None,
        metrics: Metrics | None = None,
        history_size: int = 20,
        cache_ttl: float = 15.0,
        failure_threshold: int = 3,
        reset_timeout: float = 30.0,
        retry_attempts: int = 3,
        retry_base_delay: float = 0.2,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        sleep=asyncio.sleep,
    ) -> None:
        self.connectors = {c.name: c for c in connectors}
        self.client_factory = client_factory or (
            lambda: httpx.AsyncClient(headers={"User-Agent": "integration-health-monitor/1.0"})
        )
        self.metrics = metrics or Metrics()
        self.breakers = {
            name: CircuitBreaker(failure_threshold, reset_timeout, clock=clock) for name in self.connectors
        }
        self.history: dict[str, deque[CheckResult]] = {
            name: deque(maxlen=history_size) for name in self.connectors
        }
        self.cache_ttl = cache_ttl
        self.retry_attempts = retry_attempts
        self.retry_base_delay = retry_base_delay
        self._clock = clock
        self._wall_clock = wall_clock
        self._sleep = sleep
        self._last_run = None
        self._lock = asyncio.Lock()

    async def _probe(self, connector: Connector, client: httpx.AsyncClient) -> str:
        try:
            return await connector.probe(client)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code >= 500 or exc.response.status_code == 429:
                raise RetryableStatus(f"HTTP {exc.response.status_code}") from exc
            raise

    async def check_one(self, connector: Connector, client: httpx.AsyncClient) -> CheckResult:
        breaker = self.breakers[connector.name]
        now = self._wall_clock()
        if not breaker.allow_request():
            result = CheckResult(
                connector.name,
                False,
                "short_circuited",
                None,
                0,
                f"circuit open after {breaker.consecutive_failures} failures; skipping call",
                breaker.state,
                now,
            )
            self.metrics.observe_probe(connector.name, "short_circuited", None)
        else:
            start = self._clock()
            calls = 0

            async def attempt() -> str:
                nonlocal calls
                calls += 1
                return await self._probe(connector, client)

            try:
                detail, _ = await retry_async(
                    attempt,
                    attempts=self.retry_attempts,
                    base_delay=self.retry_base_delay,
                    retry_on=(*RETRYABLE, RetryableStatus),
                    sleep=self._sleep,
                )
                breaker.record_success()
                ok, outcome = True, "success"
            except Exception as exc:
                breaker.record_failure()
                ok, outcome = False, "failure"
                detail = f"{type(exc).__name__}: {exc}".strip()[:200]
            latency = self._clock() - start
            result = CheckResult(
                connector.name,
                ok,
                outcome,
                round(latency * 1000, 1),
                calls,
                detail,
                breaker.state,
                now,
            )
            self.metrics.observe_probe(connector.name, outcome, latency)
        self.metrics.set_breaker_state(connector.name, breaker.state)
        self.history[connector.name].append(result)
        return result

    async def check_all(self, force: bool = False) -> list[CheckResult]:
        async with self._lock:
            fresh = self._last_run is not None and self._clock() - self._last_run < self.cache_ttl
            if fresh and not force:
                return [self.history[name][-1] for name in self.connectors]
            async with self.client_factory() as client:
                results = await asyncio.gather(*(self.check_one(c, client) for c in self.connectors.values()))
            self._last_run = self._clock()
            return list(results)

    def summary(self) -> list[dict]:
        rows = []
        for name, connector in self.connectors.items():
            hist = list(self.history[name])
            last = hist[-1] if hist else None
            successes = sum(1 for r in hist if r.ok)
            rows.append(
                {
                    "connector": name,
                    "label": connector.label,
                    "url": connector.url,
                    "last": asdict(last) if last else None,
                    "breaker_state": self.breakers[name].state,
                    "checks": len(hist),
                    "success_rate": round(successes / len(hist), 3) if hist else None,
                    "recent_failures": [asdict(r) for r in hist if not r.ok][-5:],
                }
            )
        return rows
