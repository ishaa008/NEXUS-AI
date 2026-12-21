"""Tiny in-process Prometheus-format metrics (no client library needed for a starter).

Per-process only: with several workers, scrape each one or switch to prometheus_client
in multiprocess mode.
"""

import threading
import time
import uuid
from collections import defaultdict

from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware

from nexus.core.logging import get_logger, request_id_var

log = get_logger("nexus.http")

_lock = threading.Lock()
_requests: dict[tuple[str, str, int], int] = defaultdict(int)
_latency_sum: dict[tuple[str, str], float] = defaultdict(float)
_latency_count: dict[tuple[str, str], int] = defaultdict(int)


def render() -> str:
    lines = [
        "# HELP nexus_http_requests_total HTTP requests by route and status.",
        "# TYPE nexus_http_requests_total counter",
    ]
    with _lock:
        for (method, route, status), n in sorted(_requests.items()):
            lines.append(
                f'nexus_http_requests_total{{method="{method}",route="{route}",'
                f'status="{status}"}} {n}'
            )
        lines += [
            "# HELP nexus_http_request_seconds Request latency.",
            "# TYPE nexus_http_request_seconds summary",
        ]
        for (method, route), total in sorted(_latency_sum.items()):
            labels = f'method="{method}",route="{route}"'
            lines.append(f"nexus_http_request_seconds_sum{{{labels}}} {total:.6f}")
            lines.append(
                f"nexus_http_request_seconds_count{{{labels}}} {_latency_count[(method, route)]}"
            )
    return "\n".join(lines) + "\n"


class ObservabilityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex
        token = request_id_var.set(rid)
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["x-request-id"] = rid
            return response
        finally:
            elapsed = time.perf_counter() - start
            route_obj = request.scope.get("route")
            # route template, not raw path, to keep label cardinality bounded
            route = getattr(route_obj, "path", "unmatched")
            with _lock:
                _requests[(request.method, route, status)] += 1
                _latency_sum[(request.method, route)] += elapsed
                _latency_count[(request.method, route)] += 1
            log.info(
                "request",
                extra={
                    "data": {
                        "method": request.method,
                        "route": route,
                        "status": status,
                        "ms": round(elapsed * 1000, 1),
                    }
                },
            )
            request_id_var.reset(token)


def install(app: FastAPI) -> None:
    app.add_middleware(ObservabilityMiddleware)
