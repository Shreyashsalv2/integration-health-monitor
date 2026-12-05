"""Minimal Prometheus text-format metrics (no client library needed)."""

from __future__ import annotations

from collections import defaultdict

DEFAULT_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)
BREAKER_VALUES = {"closed": 0, "half_open": 1, "open": 2}


def _fmt(value: float) -> str:
    return str(round(value, 6))


class Metrics:
    def __init__(self, buckets: tuple[float, ...] = DEFAULT_BUCKETS) -> None:
        self.buckets = tuple(sorted(buckets))
        self._probes: dict[tuple[str, str], int] = defaultdict(int)
        self._bucket_counts: dict[str, list[int]] = {}
        self._latency_sum: dict[str, float] = defaultdict(float)
        self._latency_count: dict[str, int] = defaultdict(int)
        self._breaker: dict[str, int] = {}

    def observe_probe(self, connector: str, outcome: str, latency_s: float | None) -> None:
        self._probes[(connector, outcome)] += 1
        if latency_s is None:
            return
        counts = self._bucket_counts.setdefault(connector, [0] * len(self.buckets))
        for i, upper in enumerate(self.buckets):
            if latency_s <= upper:
                counts[i] += 1
        self._latency_sum[connector] += latency_s
        self._latency_count[connector] += 1

    def set_breaker_state(self, connector: str, state: str) -> None:
        self._breaker[connector] = BREAKER_VALUES[state]

    def render(self) -> str:
        lines = [
            "# HELP ihm_probes_total Probes run against each integration, by outcome.",
            "# TYPE ihm_probes_total counter",
        ]
        for (conn, outcome), n in sorted(self._probes.items()):
            lines.append(f'ihm_probes_total{{connector="{conn}",outcome="{outcome}"}} {n}')

        lines += [
            "# HELP ihm_probe_latency_seconds Probe latency including retries.",
            "# TYPE ihm_probe_latency_seconds histogram",
        ]
        for conn in sorted(self._bucket_counts):
            for upper, n in zip(self.buckets, self._bucket_counts[conn], strict=True):
                lines.append(f'ihm_probe_latency_seconds_bucket{{connector="{conn}",le="{upper}"}} {n}')
            total = self._latency_count[conn]
            lines.append(f'ihm_probe_latency_seconds_bucket{{connector="{conn}",le="+Inf"}} {total}')
            latency_sum = _fmt(self._latency_sum[conn])
            lines.append(f'ihm_probe_latency_seconds_sum{{connector="{conn}"}} {latency_sum}')
            lines.append(f'ihm_probe_latency_seconds_count{{connector="{conn}"}} {total}')

        lines += [
            "# HELP ihm_circuit_breaker_state 0=closed, 1=half_open, 2=open.",
            "# TYPE ihm_circuit_breaker_state gauge",
        ]
        for conn, value in sorted(self._breaker.items()):
            lines.append(f'ihm_circuit_breaker_state{{connector="{conn}"}} {value}')
        return "\n".join(lines) + "\n"
