"""Helpers every FastAPI service uses: request metrics middleware and /health, /metrics."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import FastAPI, Request


class Metrics:
    def __init__(self) -> None:
        self.started = time.time()
        self._lock = threading.Lock()
        self.requests: dict[str, int] = defaultdict(int)
        self.errors: dict[str, int] = defaultdict(int)
        self.latency: dict[str, deque] = defaultdict(lambda: deque(maxlen=500))

    def record(self, route: str, status: int, ms: float) -> None:
        with self._lock:
            self.requests[route] += 1
            self.errors[route] += status >= 400
            self.latency[route].append(ms)

    @staticmethod
    def _pct(values, p):
        values = sorted(values)
        return round(values[min(len(values) - 1, int(p * len(values)))], 1) if values else 0.0

    def snapshot(self) -> dict:
        with self._lock:
            every = [v for d in self.latency.values() for v in d]
            return {
                "uptime_s": int(time.time() - self.started),
                "requests": sum(self.requests.values()),
                "errors": sum(self.errors.values()),
                "p50_ms": self._pct(every, 0.5),
                "p95_ms": self._pct(every, 0.95),
                "routes": {r: {"requests": n, "errors": self.errors[r], "p95_ms": self._pct(self.latency[r], 0.95)}
                           for r, n in sorted(self.requests.items())},
            }


def instrument(app: FastAPI, service: str, extra_metrics=None) -> Metrics:
    """Add request timing middleware plus GET /health and GET /metrics to a service."""
    metrics = Metrics()
    app.state.metrics = metrics

    @app.middleware("http")
    async def _track(request: Request, call_next):
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            path = getattr(request.scope.get("route"), "path", request.url.path)
            if path not in ("/health", "/metrics"):
                metrics.record(path, status, (time.perf_counter() - started) * 1000)

    @app.get("/health", include_in_schema=False)
    def health():
        return {"service": service, "ok": True}

    @app.get("/metrics", include_in_schema=False)
    def get_metrics():
        return {"service": service, **metrics.snapshot(), **(extra_metrics() if extra_metrics else {})}

    return metrics
