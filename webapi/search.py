"""Search: one query, every configured provider in parallel, merged into one ranked, de-duplicated list.

Providers (each enabled by its setting):
- searxng  self-hosted SearXNG metasearch (no per-query cost; aggregates several engines)
- brave    Brave Search API (independent index)
- serper   Serper (Google results)

The response is returned when every provider has answered or the deadline passes, whichever is first. A provider
that misses the deadline keeps running and fills the cache, so the next identical query is instant. Providers that
fail are reported in warnings; the request fails only when every provider fails, so "no results" and "search is
down" are never confused.
"""

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx

from . import config
from .cache import TTLCache


class SearchError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


_pool = ThreadPoolExecutor(max_workers=24, thread_name_prefix="search")
_outer = ThreadPoolExecutor(max_workers=8, thread_name_prefix="search-q")  # separate pool: no nested waits on _pool
_cache = TTLCache(max_items=3000)          # merged responses
_provider_cache = TTLCache(max_items=6000)  # per-provider results (late answers land here)
_client = None
_lock = threading.Lock()


def client():
    global _client
    with _lock:
        if _client is None:
            _client = httpx.Client(timeout=httpx.Timeout(10, connect=5),
                                   limits=httpx.Limits(max_connections=48, max_keepalive_connections=24, keepalive_expiry=90),
                                   headers={"User-Agent": config.USER_AGENT, "Accept": "application/json"})
        return _client


def _site_name(url):
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def _iso_date(v):
    m = _DATE.search(str(v or ""))
    return m.group(1) if m else None


def _norm(title, url, snippet, date=None, site=None):
    return {"title": (title or "").strip(), "url": (url or "").strip(), "snippet": re.sub(r"\s+", " ", snippet or "").strip(),
            "site_name": (site or "").strip() or _site_name(url or ""), "date": _iso_date(date)}


# ---------------------------------------------------------------- providers

def _searxng(query, limit):
    r = client().get(config.SEARXNG_URL.rstrip("/") + "/search",
                     params={"q": query, "format": "json", "language": "en-IN", "safesearch": 0})
    r.raise_for_status()
    out = []
    for x in r.json().get("results") or []:
        out.append(_norm(x.get("title"), x.get("url"), x.get("content"), x.get("publishedDate")))
    return out[:limit]


def _brave(query, limit):
    r = client().get("https://api.search.brave.com/res/v1/web/search",
                     params={"q": query, "count": min(limit, 20), "country": config.SEARCH_REGION.upper()},
                     headers={"X-Subscription-Token": config.BRAVE_API_KEY, "Accept-Encoding": "gzip"})
    r.raise_for_status()
    out = []
    for x in ((r.json().get("web") or {}).get("results")) or []:
        snippet = " ".join([x.get("description") or ""] + list(x.get("extra_snippets") or [])[:2])
        out.append(_norm(x.get("title"), x.get("url"), re.sub(r"</?strong>", "", snippet), x.get("page_age"),
                         (x.get("profile") or {}).get("name")))
    return out[:limit]


def _serper(query, limit):
    r = client().post("https://google.serper.dev/search",
                      json={"q": query, "gl": config.SEARCH_REGION, "num": min(limit, 20)},
                      headers={"X-API-KEY": config.SERPER_API_KEY, "Content-Type": "application/json"})
    r.raise_for_status()
    out = []
    for x in r.json().get("organic") or []:
        out.append(_norm(x.get("title"), x.get("link"), x.get("snippet"), x.get("date")))
    return out[:limit]


PROVIDERS = {
    "searxng": (_searxng, lambda: bool(config.SEARXNG_URL)),
    "brave": (_brave, lambda: bool(config.BRAVE_API_KEY)),
    "serper": (_serper, lambda: bool(config.SERPER_API_KEY)),
}


def enabled(names=None):
    wanted = names or config.SEARCH_PROVIDERS
    return [n for n in wanted if n in PROVIDERS and PROVIDERS[n][1]()]


# ---------------------------------------------------------------- merge

_TRACKING = re.compile(r"^(utm_|fbclid|gclid|ref$|ref_|source$)")


def canonical_url(url):
    """Comparable form of a URL: no scheme difference, www., fragment, trailing slash or tracking parameters."""
    try:
        u = urlparse(url.strip())
    except ValueError:
        return url
    host = (u.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    q = urlencode(sorted((k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if not _TRACKING.match(k.lower())))
    return urlunparse(("", host, u.path.rstrip("/") or "/", "", q, ""))


def merge(per_provider, limit):
    """Interleave providers by rank (best result of each first), de-duplicate by canonical URL, keep the longest
    snippet and every provider that returned the URL."""
    merged, order = {}, []
    lists = [(name, res) for name, res in per_provider if res]
    depth = max((len(r) for _, r in lists), default=0)
    for i in range(depth):
        for name, res in lists:
            if i >= len(res) or not res[i].get("url"):
                continue
            r = res[i]
            key = canonical_url(r["url"])
            if key not in merged:
                merged[key] = dict(r, providers=[name], site_name=r.get("site_name") or _site_name(r["url"]))
                order.append(key)
            else:
                m = merged[key]
                if name not in m["providers"]:
                    m["providers"].append(name)
                if len(r.get("snippet") or "") > len(m.get("snippet") or ""):
                    m["snippet"] = r["snippet"]
                m["date"] = m.get("date") or r.get("date")
    # a URL several independent providers agree on is a stronger result: nudge it up, stably
    ranked = sorted(enumerate(order), key=lambda p: (p[0] - 3 * (len(merged[p[1]]["providers"]) - 1)))
    out = []
    for pos, (_, key) in enumerate(ranked[:limit], 1):
        out.append(dict(merged[key], position=pos))
    return out


# ---------------------------------------------------------------- public

def _run_provider(name, query, limit):
    key = f"{name}|{query}|{limit}"
    hit = _provider_cache.get(key)
    if hit is not None:
        return hit, 0, True
    t0 = time.perf_counter()
    res = PROVIDERS[name][0](query, limit)
    _provider_cache.set(key, res, config.SEARCH_CACHE_SECONDS)
    return res, int((time.perf_counter() - t0) * 1000), False


def search(query, limit=10, providers=None, fresh=False, deadline_ms=None):
    """-> {query, results, providers: {name: {count, ms, cached?, error?}}, warnings, ms, cached}; raises SearchError."""
    query = (query or "").strip()
    if not query:
        raise SearchError("bad_request", "query is empty")
    if len(query) > 400:
        raise SearchError("bad_request", "query is longer than 400 characters")
    limit = max(1, min(int(limit or 10), 50))
    names = enabled(providers)
    if not names:
        raise SearchError("no_provider", "no search provider is configured (set SEARXNG_URL, BRAVE_API_KEY or SERPER_API_KEY)")
    key = f"{','.join(names)}|{query}|{limit}"
    if not fresh:
        hit = _cache.get(key)
        if hit is not None:
            return dict(hit, cached=True, ms=0)

    t0 = time.perf_counter()
    if fresh:
        for n in names:
            _provider_cache.data.pop(f"{n}|{query}|{limit}", None)
    futures = {_pool.submit(_run_provider, n, query, limit): n for n in names}
    done, _ = wait(futures, timeout=(deadline_ms or config.SEARCH_DEADLINE_MS) / 1000)
    per, report, warnings = [], {}, []
    for f, name in futures.items():
        if f not in done:
            report[name] = {"error": "timeout"}
            warnings.append(f"{name} did not answer within the deadline")
            continue
        try:
            res, ms, cached = f.result()
            per.append((name, res))
            report[name] = {"count": len(res), "ms": ms, "cached": cached}
        except httpx.HTTPStatusError as e:
            report[name] = {"error": f"HTTP {e.response.status_code}"}
            warnings.append(f"{name} returned HTTP {e.response.status_code}")
        except Exception as e:
            report[name] = {"error": type(e).__name__}
            warnings.append(f"{name} failed: {type(e).__name__}")
    if not per:
        raise SearchError("upstream_failed", "every search provider failed: " + "; ".join(warnings))
    out = {"query": query, "results": merge(per, limit), "providers": report, "warnings": warnings,
           "ms": int((time.perf_counter() - t0) * 1000), "cached": False}
    if not warnings:  # only complete answers are reused
        _cache.set(key, out, config.SEARCH_CACHE_SECONDS)
    return out


def search_many(queries, **opts):
    """Several queries in parallel (BidReady's web check sends two at once). -> [(query, result | None, error | None)]"""
    futures = [(q, _outer.submit(search, q, **opts)) for q in queries]
    out = []
    for q, f in futures:
        try:
            out.append((q, f.result(), None))
        except SearchError as e:
            out.append((q, None, str(e)))
    return out
