"""BidReady Web API: search, fetch and monitor the web with our own index, crawler and reader.

Run:   python -m uvicorn webapi.app:app --host 0.0.0.0 --port 8100
Every response uses one envelope:
  {request_id, status: success|partial|failed, data, warnings, errors, usage: {provider, cached, duration_ms}}
"""

import hashlib
import hmac
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__, config, crawler, fetch, index, monitors, search, store

app = FastAPI(title="BidReady Web API", version=__version__, docs_url="/docs", redoc_url=None)


class APIError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code = status, code


# ---------------------------------------------------------------- envelope

def envelope(request, data=None, status="success", warnings=None, errors=None, cached=False, provider="internal",
             http_status=200, extra_headers=None):
    ms = int((time.perf_counter() - request.state.t0) * 1000) if hasattr(request.state, "t0") else 0
    body = {"request_id": getattr(request.state, "rid", None), "status": status, "data": data,
            "warnings": warnings or [], "errors": errors or [],
            "usage": {"provider": provider, "cached": cached, "duration_ms": ms}}
    return JSONResponse(body, status_code=http_status, headers=extra_headers)


@app.middleware("http")
async def _request_meta(request: Request, call_next):
    request.state.t0 = time.perf_counter()
    request.state.rid = request.headers.get("x-request-id") or "req_" + secrets.token_hex(8)
    resp = await call_next(request)
    resp.headers["X-Request-Id"] = request.state.rid
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.exception_handler(APIError)
async def _api_error(request, e: APIError):
    return envelope(request, None, "failed", errors=[{"code": e.code, "message": str(e)}], http_status=e.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error(request, e):
    return envelope(request, None, "failed", errors=[{"code": "http_error", "message": str(e.detail)}], http_status=e.status_code)


@app.exception_handler(RequestValidationError)
async def _validation_error(request, e):
    msg = "; ".join(f"{'.'.join(str(x) for x in err.get('loc', []))}: {err.get('msg')}" for err in e.errors()[:5])
    return envelope(request, None, "failed", errors=[{"code": "bad_request", "message": msg}], http_status=422)


@app.exception_handler(Exception)
async def _unexpected(request, e):
    return envelope(request, None, "failed", errors=[{"code": "internal_error", "message": "unexpected server error"}],
                    http_status=500)


# ---------------------------------------------------------------- auth and limits

_hits, _hits_lock = {}, threading.Lock()


def _key(request):
    key = request.headers.get("x-api-key") or ""
    auth = request.headers.get("authorization") or ""
    if not key and auth.lower().startswith("bearer "):
        key = auth[7:].strip()
    return key


def owner_for(request):
    """The caller's identity: a hash of its API key (keys are never stored). Open mode (no keys set) = 'local'."""
    if not config.API_KEYS:
        return "local"
    key = _key(request)
    if not key or not any(hmac.compare_digest(key, k) for k in config.API_KEYS):
        raise APIError(401, "unauthorized", "missing or invalid API key (X-API-Key header)")
    return "k_" + hashlib.sha256(key.encode()).hexdigest()[:24]


def limit(owner, cost=1):
    now = time.time()
    with _hits_lock:
        q = _hits.setdefault(owner, deque())
        while q and q[0] <= now - 60:
            q.popleft()
        if len(q) + cost > config.RATE_LIMIT_PER_MIN:
            raise APIError(429, "rate_limited", f"more than {config.RATE_LIMIT_PER_MIN} requests a minute; slow down")
        q.extend([now] * cost)


def _today():
    return datetime.now(timezone.utc).date().isoformat()


def _count(owner, kind, n=1):
    try:
        store.count(owner, _today(), kind, n)
    except Exception:
        pass


def _guard(request, cost=1):
    owner = owner_for(request)
    limit(owner, cost)
    return owner


# ---------------------------------------------------------------- health

@app.get("/healthz")
def healthz(request: Request):
    return envelope(request, {"ok": True, "version": __version__, "search_providers": search.enabled(),
                              "browser": fetch.browser.check(), "db": store.ok(),
                              "scheduler": config.SCHEDULER == "on", "auth": bool(config.API_KEYS)})


# ---------------------------------------------------------------- search

def _search(request, query, limit_n):
    owner = _guard(request)
    try:
        res = search.search(query, limit=limit_n)
    except search.SearchError as e:
        raise APIError(400 if e.code == "bad_request" else 503, e.code, str(e)) from e
    _count(owner, "search")
    return envelope(request, {"query": res["query"], "results": res["results"], "ms": res["ms"]}, provider="bidready")


@app.get("/v1/search")
def search_get(request: Request, query: str = "", q: str = "", limit: int = 10):
    return _search(request, query or q, limit)


@app.post("/v1/search")
def search_post(request: Request, body: dict):
    return _search(request, str(body.get("query") or ""), body.get("limit") or 10)


# ---------------------------------------------------------------- index

@app.get("/v1/index")
def index_stats(request: Request):
    _guard(request)
    return envelope(request, dict(index.stats(), crawls=crawler.status()))


@app.post("/v1/index")
def index_add(request: Request, body: dict):
    """Add tenders to the shared index. Every caller searches it, so only keys in WEBAPI_INDEX_KEYS may write."""
    _guard(request)
    if config.API_KEYS and not any(hmac.compare_digest(_key(request).encode(), k.encode()) for k in config.INDEX_KEYS):
        raise APIError(403, "forbidden", "this key may not add documents (see WEBAPI_INDEX_KEYS)")
    docs = body.get("documents")
    if not isinstance(docs, list) or not docs or len(docs) > 200:
        raise APIError(400, "bad_request", "documents must be a list of 1 to 200 objects")
    return envelope(request, index.add(docs))


# ---------------------------------------------------------------- fetch

@app.post("/v1/fetch")
def fetch_post(request: Request, body: dict):
    urls = body.get("urls") or ([body["url"]] if body.get("url") else [])
    if not isinstance(urls, list) or not urls or not all(isinstance(u, str) for u in urls):
        raise APIError(400, "bad_request", "urls must be a non-empty list of URLs")
    if len(urls) > config.FETCH_MAX_URLS:
        raise APIError(400, "bad_request", f"at most {config.FETCH_MAX_URLS} URLs per request")
    owner = _guard(request, cost=len(urls))
    opts = {"fmt": body.get("format") or "markdown", "render": body.get("render") or "auto",
            "wait_for": body.get("wait_for") or None, "include_links": bool(body.get("include_links")),
            "max_chars": max(1000, min(int(body.get("max_chars") or 200_000), 1_000_000)), "fresh": bool(body.get("fresh")),
            "method": body.get("method") or "GET", "body": body.get("body"), "headers": body.get("headers") or None}
    if opts["body"] is not None and not isinstance(opts["body"], str):
        raise APIError(400, "bad_request", "body must be a string (send JSON as a string with a content-type header)")
    if opts["headers"] is not None and not isinstance(opts["headers"], dict):
        raise APIError(400, "bad_request", "headers must be an object")
    if opts["fmt"] not in ("markdown", "text", "html") or opts["render"] not in ("auto", "always", "never"):
        raise APIError(400, "bad_request", "format must be markdown|text|html and render auto|always|never")
    results, errors = fetch.fetch_many(urls, **opts)
    _count(owner, "fetch", len(results))
    if any(r.get("rendered") for r in results):
        _count(owner, "render", sum(1 for r in results if r.get("rendered")))
    status = "success" if not errors else ("partial" if results else "failed")
    return envelope(request, {"results": results, "errors": errors}, status,
                    errors=[{"code": e["code"], "message": f"{e['url']}: {e['error']}"} for e in errors],
                    cached=bool(results) and all(r.get("cached") for r in results),
                    http_status=200 if results else 502)


# ---------------------------------------------------------------- monitors

def _mon(request, fn, *args, status=200, **kw):
    try:
        data = fn(*args, **kw)
    except monitors.MonitorError as e:
        raise APIError(e.status, e.code, str(e)) from e
    return envelope(request, data, http_status=status)


@app.post("/v1/monitors")
def monitor_create(request: Request, body: dict):
    owner = _guard(request, cost=2)
    try:
        data, created = monitors.create(owner, body, request.headers.get("idempotency-key"))
    except monitors.MonitorError as e:
        raise APIError(e.status, e.code, str(e)) from e
    if created:
        _count(owner, "monitor_run")
    return envelope(request, data, http_status=201 if created else 200)


@app.get("/v1/monitors")
def monitor_list(request: Request):
    return _mon(request, monitors.listing, _guard(request))


@app.get("/v1/monitors/{mid}")
def monitor_get(request: Request, mid: str):
    return _mon(request, monitors.get, _guard(request), mid)


@app.patch("/v1/monitors/{mid}")
def monitor_update(request: Request, mid: str, body: dict):
    return _mon(request, monitors.update, _guard(request), mid, body)


@app.delete("/v1/monitors/{mid}")
def monitor_delete(request: Request, mid: str):
    return _mon(request, monitors.delete, _guard(request), mid)


@app.post("/v1/monitors/{mid}/runs")
def monitor_run(request: Request, mid: str):
    owner = _guard(request, cost=2)
    resp = _mon(request, monitors.run_now, owner, mid)
    _count(owner, "monitor_run")
    return resp


@app.get("/v1/monitors/{mid}/runs")
def monitor_runs(request: Request, mid: str, limit: int = 20):
    return _mon(request, monitors.runs, _guard(request), mid, limit)


# ---------------------------------------------------------------- scheduler and usage

def _cron_allowed(request):
    auth = request.headers.get("authorization") or ""
    if config.CRON_SECRET and hmac.compare_digest(auth, f"Bearer {config.CRON_SECRET}"):
        return True
    try:
        owner_for(request)
        return bool(config.API_KEYS) or not config.CRON_SECRET
    except APIError:
        return False


@app.api_route("/v1/cron/tick", methods=["GET", "POST"])
def cron_tick(request: Request):
    """Run due crawls, then due monitors. For hosts without a long-running process (an external cron calls this every few minutes)."""
    if not _cron_allowed(request):
        raise APIError(401, "unauthorized", "cron secret or API key required")
    crawled = crawler.tick(budget_s=30)
    return envelope(request, dict(monitors.tick(), crawled=crawled))


@app.get("/v1/usage")
def usage(request: Request, days: int = 30):
    owner = _guard(request)
    since = (datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 366)))).date().isoformat()
    rows = store.usage(owner, since)
    totals = {}
    for r in rows:
        totals[r["kind"]] = totals.get(r["kind"], 0) + r["count"]
    return envelope(request, {"since": since, "totals": totals, "days": rows})


@app.on_event("startup")
def _startup():
    index.ensure_seeded()
    if config.SCHEDULER == "on":
        monitors.start_scheduler()
