from app.metrics import Metrics


def test_counts_probes_by_connector_and_outcome():
    m = Metrics()
    m.observe_probe("github", "success", 0.12)
    m.observe_probe("github", "success", 0.30)
    m.observe_probe("github", "failure", 2.0)
    text = m.render()
    assert 'ihm_probes_total{connector="github",outcome="success"} 2' in text
    assert 'ihm_probes_total{connector="github",outcome="failure"} 1' in text


def test_latency_histogram_is_cumulative():
    m = Metrics(buckets=(0.1, 0.5, 1.0))
    m.observe_probe("x", "success", 0.05)
    m.observe_probe("x", "success", 0.4)
    m.observe_probe("x", "success", 3.0)
    text = m.render()
    assert 'ihm_probe_latency_seconds_bucket{connector="x",le="0.1"} 1' in text
    assert 'ihm_probe_latency_seconds_bucket{connector="x",le="0.5"} 2' in text
    assert 'ihm_probe_latency_seconds_bucket{connector="x",le="1.0"} 2' in text
    assert 'ihm_probe_latency_seconds_bucket{connector="x",le="+Inf"} 3' in text
    assert 'ihm_probe_latency_seconds_count{connector="x"} 3' in text
    assert 'ihm_probe_latency_seconds_sum{connector="x"} 3.45' in text


def test_short_circuited_probes_have_no_latency():
    m = Metrics()
    m.observe_probe("x", "short_circuited", None)
    text = m.render()
    assert 'ihm_probes_total{connector="x",outcome="short_circuited"} 1' in text
    assert "ihm_probe_latency_seconds_count" not in text


def test_breaker_state_gauge():
    m = Metrics()
    m.set_breaker_state("x", "open")
    text = m.render()
    assert 'ihm_circuit_breaker_state{connector="x"} 2' in text
    m.set_breaker_state("x", "closed")
    assert 'ihm_circuit_breaker_state{connector="x"} 0' in m.render()


def test_render_has_help_and_type_lines():
    text = Metrics().render()
    assert "# TYPE ihm_probes_total counter" in text
    assert "# TYPE ihm_probe_latency_seconds histogram" in text
    assert "# TYPE ihm_circuit_breaker_state gauge" in text
    assert text.endswith("\n")
