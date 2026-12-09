"""The one way BidReady talks to the Web API.

- WEBAPI_URL set   -> HTTP calls to that deployment, authenticated with WEBAPI_KEY.
- WEBAPI_URL unset -> the same engine runs in-process (no network hop; fastest for a single server).

Every method returns the envelope's `data` and raises WebAPIError(code, message) on failure, so callers never
depend on how the API is deployed or which search provider answered.
"""

import json
import os
import urllib.error
import urllib.request


class WebAPIError(Exception):
    def __init__(self, code, message, status=None):
        super().__init__(message)
        self.code, self.status = code, status


def remote_url():
    return (os.environ.get("WEBAPI_URL") or "").strip().rstrip("/")


def mode():
    return "remote" if remote_url() else "local"


def _http(method, path, body=None, timeout=45, headers=None):
    base = remote_url()
    data = json.dumps(body).encode() if body is not None else None
    h = {"Accept": "application/json", "User-Agent": "BidReady/1.0"}
    if data is not None:
        h["Content-Type"] = "application/json"
    key = (os.environ.get("WEBAPI_KEY") or "").strip()
    if key:
        h["X-API-Key"] = key
    h.update(headers or {})
    req = urllib.request.Request(base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            env = json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            env = json.loads(e.read().decode("utf-8") or "{}")
        except (ValueError, OSError):
            raise WebAPIError("http_error", f"Web API HTTP {e.code}", e.code) from e
        err = (env.get("errors") or [{}])[0]
        if env.get("data") and env.get("status") in ("partial", "failed") and e.code == 502:
            return env  # fetch: every URL failed, the per-URL errors are in data
        raise WebAPIError(err.get("code") or "http_error", f"Web API HTTP {e.code}: {err.get('message') or ''}".strip(": "),
                          e.code) from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise WebAPIError("unreachable", f"could not reach the Web API: {getattr(e, 'reason', e)}") from e
    except ValueError as e:
        raise WebAPIError("bad_response", "the Web API returned invalid JSON") from e
    return env


# ---------------------------------------------------------------- search

def search(query, limit=10, fresh=False):
    """-> {results: [{title, url, snippet, site_name, date, position, providers}], ms, cached, warnings, providers}"""
    if mode() == "remote":
        env = _http("POST", "/v1/search", {"query": query, "limit": limit, "fresh": fresh}, timeout=20)
        d = env.get("data") or {}
        return {"results": d.get("results") or [], "ms": d.get("ms", env.get("usage", {}).get("duration_ms", 0)),
                "cached": (env.get("usage") or {}).get("cached", False), "warnings": env.get("warnings") or [],
                "providers": d.get("providers") or {}}
    from . import search as engine
    try:
        return engine.search(query, limit=limit, fresh=fresh)
    except engine.SearchError as e:
        raise WebAPIError(e.code, str(e)) from e


def search_many(queries, limit=10):
    """Several searches at once. -> [(query, result | None, error | None)]"""
    if mode() == "remote":
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=max(1, len(queries))) as pool:
            futures = [(q, pool.submit(search, q, limit)) for q in queries]
        out = []
        for q, f in futures:
            try:
                out.append((q, f.result(), None))
            except WebAPIError as e:
                out.append((q, None, str(e)))
        return out
    from . import search as engine
    return engine.search_many(queries, limit=limit)


# ---------------------------------------------------------------- fetch

def fetch(url, fmt="markdown", render="auto", wait_for=None, fresh=False, include_links=False, method="GET", body=None,
          headers=None):
    """-> {url, final_url, title, text, rendered, ms, cached, ...}; raises WebAPIError."""
    if mode() == "remote":
        env = _http("POST", "/v1/fetch", {"urls": [url], "format": fmt, "render": render, "wait_for": wait_for,
                                          "fresh": fresh, "include_links": include_links,
                                          "method": method, "body": body, "headers": headers}, timeout=60)
        d = env.get("data") or {}
        if d.get("results"):
            return d["results"][0]
        err = (d.get("errors") or [{}])[0]
        raise WebAPIError(err.get("code") or "fetch_failed", err.get("error") or "no content")
    from . import fetch as engine
    try:
        return engine.fetch_one(url, fmt=fmt, render=render, wait_for=wait_for, fresh=fresh, include_links=include_links,
                                method=method, body=body, headers=headers)
    except engine.FetchError as e:
        raise WebAPIError(e.code, str(e)) from e


# ---------------------------------------------------------------- monitors

def monitors(method, path, body=None, idempotency_key=None):
    """Monitor calls by REST path ('/v1/monitors', '/v1/monitors/{id}', '/v1/monitors/{id}/runs')."""
    if mode() == "remote":
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        return _http(method, path, body, timeout=60, headers=headers).get("data") or {}
    from . import monitors as engine
    owner = "local"
    parts = [p for p in path.split("/") if p][2:]  # after v1/monitors
    try:
        if not parts:
            if method == "POST":
                return engine.create(owner, body or {}, idempotency_key)[0]
            return engine.listing(owner)
        mid = parts[0]
        if len(parts) == 2 and parts[1] == "runs":
            return engine.run_now(owner, mid) if method == "POST" else engine.runs(owner, mid)
        if method == "GET":
            return engine.get(owner, mid)
        if method == "PATCH":
            return engine.update(owner, mid, body or {})
        if method == "DELETE":
            return engine.delete(owner, mid)
    except engine.MonitorError as e:
        raise WebAPIError(e.code, str(e), e.status) from e
    raise WebAPIError("bad_request", f"unsupported monitor call {method} {path}")


def health():
    """-> {mode, ok, search_providers, browser, ...}; never raises."""
    try:
        if mode() == "remote":
            d = _http("GET", "/healthz", timeout=5).get("data") or {}
        else:
            from . import fetch as f, search as s, store
            d = {"ok": True, "search_providers": s.enabled(), "browser": f.browser.check(), "db": store.ok()}
        return dict(d, mode=mode())
    except WebAPIError as e:
        return {"mode": mode(), "ok": False, "error": str(e)}
