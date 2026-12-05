# Integration Health Monitor

Monitors third-party API integrations with retries, circuit breakers, health checks and Prometheus metrics.

**Live demo:** https://integration-health-monitor.vercel.app

![Dashboard](docs/dashboard.png)

## Features

- **Pluggable connectors.** Each integration is a small `Connector` subclass that names its endpoint and validates the payload it depends on. Four ship by default: GitHub Status, Open-Meteo, Frankfurter FX rates and Wikipedia REST. None of them needs an API key.
- **Retries with exponential backoff.** Network errors, timeouts, HTTP 5xx and 429 are retried (3 attempts, 0.2 s → 0.4 s, capped at 2 s). A 4xx or an invalid payload fails at once, because retrying won't fix it.
- **Circuit breaker per connector.** After 3 failures in a row the breaker opens and calls are skipped for 30 s. Then one trial call is allowed (half-open): success closes it, failure opens it again. One broken integration never slows down the others.
- **Health endpoints.**
  - `/healthz` is liveness: it never calls the integrations.
  - `/readyz` is readiness: it returns 200 when every integration is up, and 503 with the list of failing ones otherwise.
- **Prometheus metrics** at `/metrics`: probe counts by outcome, a latency histogram and breaker state, in the standard text format with no client library.
- **Dashboard** at `/` showing each integration's result, latency, attempts, success rate, breaker state and last failure.
- **JSON API** at `/api/status`. Add `?refresh=true` to bypass the 15 s cache. OpenAPI docs are at `/docs`.

## Architecture

```
            ┌──────────── FastAPI (app/main.py) ────────────┐
 browser ──▶│  /   /api/status   /readyz   /healthz  /metrics│
            └──────────────┬─────────────────────────────────┘
                           │ check_all() — cached for 15 s
                    ┌──────▼──────┐
                    │   Monitor   │  history (last 20 per connector)
                    └──────┬──────┘
          per connector:   │  CircuitBreaker ──▶ retry_async ──▶ Connector.probe()
                           │                                        │
                           ▼                                        ▼
                     Metrics (Prometheus text)              httpx ──▶ third-party API
```

| File | Role |
|---|---|
| `app/connectors.py` | `Connector` base class and the four integrations |
| `app/reliability.py` | `CircuitBreaker` and `retry_async` |
| `app/monitor.py` | Runs all connectors concurrently, applies the reliability rules, keeps bounded history |
| `app/metrics.py` | Counters, histogram and gauge rendered in Prometheus text format |
| `app/main.py` | FastAPI app and endpoints |

**Limits.** On Vercel's serverless runtime, checks run when a page or endpoint is requested, not on a timer. History and metrics live in memory, so they reset when an instance restarts and can differ between instances. A long-running deployment (the Docker image) keeps them for the process lifetime.

## Stack

Python 3.12 · FastAPI · httpx · pytest · ruff · Docker · GitHub Actions · Vercel

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
# open http://127.0.0.1:8000
```

With Docker:

```bash
docker compose up --build
# open http://127.0.0.1:8000
```

The image runs as a non-root user and has a `HEALTHCHECK` on `/healthz`.

## Tests

```bash
pytest            # 44 tests, no network: external APIs are faked with httpx.MockTransport
ruff check . && ruff format --check .
```

The tests cover:
- breaker state changes
- backoff timing
- which errors are retried
- short-circuiting while the breaker is open
- caching
- bounded history
- metric output
- payload validation
- every endpoint

## CI/CD

- **CI** (`.github/workflows/ci.yml`) runs on every push and pull request:
  1. lint and run the tests
  2. build the Docker image
  3. start the container and smoke-test `/healthz` and `/metrics`
- **CD:** the repo is connected to Vercel, so every push to `main` deploys to production automatically.

## License

MIT
