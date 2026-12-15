"""DocsQA as an HTTP service.

    uvicorn app:app --app-dir 07-deployment --port 8080      # or: make serve

    POST /v1/ask          {"question": "..."}  ->  JSON answer with citations (cached)
    POST /v1/ask/stream   {"question": "..."}  ->  Server-Sent Events: token events, then done
    GET  /healthz         liveness: the process is up
    GET  /readyz          readiness: docs indexed and an API key configured
    GET  /metrics         requests, errors, cache hit rate, cost, latency percentiles (JSON)
    GET  /dashboard       a small page that charts /metrics

Production behaviour, each covered by a test:
- request IDs (X-Request-ID, echoed or generated) on every response and log line
- per-client token-bucket rate limit (429 + Retry-After)
- a concurrency cap on model calls; when it is full, 503 + Retry-After instead of queueing forever
- upstream timeouts and errors become 503 with a fallback message, not a stack trace
- optional API keys (SERVICE_API_KEYS); input length validation

Settings come from the environment (see Settings), so the same image runs locally,
in docker-compose and on Cloud Run.
"""

from __future__ import annotations

import json
import logging
import os
import statistics
import threading
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import _p7_paths  # noqa: F401
from cache import RateLimiter, ResponseCache
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from qa import DocsQAService

from common import LLM
from common.llm import resolve_api_key

log = logging.getLogger("docsqa")
UNAVAILABLE = "DocsQA is temporarily unavailable. Please try again shortly, or contact support@nimbus.example."


@dataclass
class Settings:
    model: str = "fast"
    cache: bool = True
    cache_ttl_s: float = 3600.0
    max_concurrency: int = 8
    queue_timeout_s: float = 2.0
    timeout_s: float = 20.0
    rate_per_min: float = 120.0
    burst: int = 20
    api_keys: list[str] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ.get
        return cls(
            model=env("DOCSQA_MODEL", "fast"),
            cache=env("DOCSQA_CACHE", "1") == "1",
            cache_ttl_s=float(env("DOCSQA_CACHE_TTL_S", "3600")),
            max_concurrency=int(env("DOCSQA_MAX_CONCURRENCY", "8")),
            queue_timeout_s=float(env("DOCSQA_QUEUE_TIMEOUT_S", "2")),
            timeout_s=float(env("DOCSQA_TIMEOUT_S", "20")),
            rate_per_min=float(env("DOCSQA_RATE_PER_MIN", "120")),
            burst=int(env("DOCSQA_BURST", "20")),
            api_keys=[k for k in env("SERVICE_API_KEYS", "").split(",") if k],
        )


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class Metrics:
    """In-process counters. One instance per replica; a real deployment exports these to
    Prometheus or Cloud Monitoring and aggregates across replicas."""

    def __init__(self):
        self.lock = threading.Lock()
        self.counts: dict[str, int] = {}
        self.latencies: list[float] = []
        self.first_token: list[float] = []
        self.cost_usd = 0.0

    def inc(self, name: str) -> None:
        with self.lock:
            self.counts[name] = self.counts.get(name, 0) + 1

    def observe(self, latency_s: float, cost_usd: float = 0.0, first_token_s: float | None = None) -> None:
        with self.lock:
            self.latencies.append(latency_s)
            self.cost_usd += cost_usd
            if first_token_s is not None:
                self.first_token.append(first_token_s)

    @staticmethod
    def pct(xs: list[float], q: float) -> float | None:
        if not xs:
            return None
        xs = sorted(xs)
        return round(xs[max(0, int(round(q * len(xs))) - 1)], 3)

    def snapshot(self) -> dict:
        with self.lock:
            lat, ft = list(self.latencies), list(self.first_token)
            return {
                "counts": dict(self.counts),
                "cost_usd": round(self.cost_usd, 6),
                "latency_s": {"p50": round(statistics.median(lat), 3) if lat else None, "p95": self.pct(lat, 0.95), "n": len(lat)},
                "first_token_s": {"p50": round(statistics.median(ft), 3) if ft else None, "p95": self.pct(ft, 0.95), "n": len(ft)},
            }  # fmt: skip


def create_app(service: DocsQAService | None = None, settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    state: dict = {
        "service": service,
        "needs_key": service is None,
    }  # an injected service (tests) brings its own client
    cache = ResponseCache(ttl_s=settings.cache_ttl_s) if settings.cache else None
    limiter = RateLimiter(settings.rate_per_min, settings.burst)
    slots = threading.BoundedSemaphore(settings.max_concurrency)
    metrics = Metrics()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if state["service"] is None:  # build the index once per process, not per request
            state["service"] = DocsQAService(
                LLM(log_name="p7_service"), model=settings.model, timeout_s=settings.timeout_s
            )
        yield

    app = FastAPI(title="DocsQA", version="1.0", lifespan=lifespan)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        request.state.request_id = rid
        path = request.url.path
        if path.startswith("/v1/"):
            key = request.headers.get("x-api-key", "")
            if settings.api_keys and key not in settings.api_keys:
                metrics.inc("unauthorized")
                return JSONResponse({"error": "invalid or missing API key"}, 401, headers={"X-Request-ID": rid})
            client = key or (request.client.host if request.client else "unknown")
            if not limiter.allow(client):
                metrics.inc("rate_limited")
                return JSONResponse(
                    {"error": "rate limit exceeded"}, 429, headers={"Retry-After": "1", "X-Request-ID": rid}
                )
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        log.info(json.dumps({"request_id": rid, "path": path, "status": response.status_code,
                             "ms": round(1000 * (time.perf_counter() - start), 1)}))  # fmt: skip
        return response

    def busy(rid: str) -> JSONResponse:
        metrics.inc("busy")
        return JSONResponse(
            {"error": "busy", "answer": UNAVAILABLE}, 503, headers={"Retry-After": "2", "X-Request-ID": rid}
        )

    @app.post("/v1/ask")
    def ask(body: AskRequest, request: Request):
        rid, svc = request.state.request_id, state["service"]
        metrics.inc("ask")
        start = time.perf_counter()
        if cache and (hit := cache.get(svc.version, body.question)):
            metrics.inc("cache_hit")
            metrics.observe(time.perf_counter() - start)
            return JSONResponse({**hit, "cached": True, "request_id": rid}, headers={"X-Cache": "HIT"})
        if not slots.acquire(timeout=settings.queue_timeout_s):
            return busy(rid)
        try:
            res = svc.ask(body.question)
        except Exception as exc:  # timeout, overload, network: degrade, don't crash
            metrics.inc("upstream_error")
            log.warning(json.dumps({"request_id": rid, "error": f"{type(exc).__name__}: {exc}"}))
            return JSONResponse({"error": "upstream", "answer": UNAVAILABLE}, 503, headers={"Retry-After": "5"})
        finally:
            slots.release()
        out = {
            "answerable": res.answer.answerable,
            "answer": res.answer.answer,
            "citations": res.answer.citations,
            "sources": [c.context for c in res.cited_chunks],
            "cost_usd": res.total_cost_usd,
        }
        if cache:
            cache.put(svc.version, body.question, out)
        metrics.observe(time.perf_counter() - start, res.total_cost_usd)
        return JSONResponse(
            {**out, "cached": False, "request_id": rid}, headers={"X-Cache": "MISS" if cache else "OFF"}
        )

    @app.post("/v1/ask/stream")
    def ask_stream(body: AskRequest, request: Request):
        rid, svc = request.state.request_id, state["service"]
        metrics.inc("stream")
        if not slots.acquire(timeout=settings.queue_timeout_s):
            return busy(rid)

        def events():
            start = time.perf_counter()
            try:
                for e in svc.stream(body.question):
                    if e["type"] == "done":
                        metrics.observe(time.perf_counter() - start, e["cost_usd"], e["first_token_s"])
                    yield f"event: {e['type']}\ndata: {json.dumps(e)}\n\n"
            except Exception as exc:
                metrics.inc("upstream_error")
                log.warning(json.dumps({"request_id": rid, "error": f"{type(exc).__name__}: {exc}"}))
                yield f"event: error\ndata: {json.dumps({'error': 'upstream', 'answer': UNAVAILABLE})}\n\n"
            finally:
                slots.release()

        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz():
        svc = state["service"]
        ready = svc is not None and (not state["needs_key"] or resolve_api_key() is not None)
        body = {"ready": ready, "version": svc.version if svc else None}
        return JSONResponse(body, 200 if ready else 503)

    @app.get("/metrics")
    def get_metrics():
        snap = metrics.snapshot()
        snap["cache"] = cache.stats() if cache else None
        snap["settings"] = {
            "model": settings.model,
            "cache": settings.cache,
            "max_concurrency": settings.max_concurrency,
        }
        return snap

    @app.get("/dashboard", response_class=HTMLResponse)
    def dashboard():
        return (Path(__file__).parent / "dashboard.html").read_text()

    return app


logging.basicConfig(level=logging.INFO, format="%(message)s")
app = create_app()
