"""FastAPI app: dashboard, health endpoints, JSON status and Prometheus metrics."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse

from . import __version__
from .connectors import default_connectors
from .monitor import Monitor

DASHBOARD = (Path(__file__).parent / "dashboard.html").read_text(encoding="utf-8")


def create_app(monitor: Monitor | None = None) -> FastAPI:
    monitor = monitor or Monitor(default_connectors())
    app = FastAPI(title="Integration Health Monitor", version=__version__)
    app.state.monitor = monitor

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def dashboard() -> str:
        return DASHBOARD

    @app.get("/healthz")
    async def healthz() -> dict:
        """Liveness: the service itself is up. Never calls the integrations."""
        return {"status": "ok", "version": __version__}

    @app.get("/readyz")
    async def readyz() -> JSONResponse:
        """Readiness: 200 only if every integration is reachable, else 503."""
        results = await monitor.check_all()
        down = [r.connector for r in results if not r.ok]
        body = {"ready": not down, "down": down}
        return JSONResponse(body, status_code=503 if down else 200)

    @app.get("/api/status")
    async def status(refresh: bool = Query(False, description="Bypass the cache")) -> dict:
        results = await monitor.check_all(force=refresh)
        return {
            "healthy": sum(r.ok for r in results),
            "total": len(results),
            "cache_ttl_seconds": monitor.cache_ttl,
            "connectors": monitor.summary(),
        }

    @app.get("/metrics", response_class=PlainTextResponse)
    async def metrics() -> str:
        return monitor.metrics.render()

    return app


app = create_app()
