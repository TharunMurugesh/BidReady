"""Search: answered entirely by our own index (webapi/index.py). Nothing is sent to an outside search engine.

An empty result list means the index holds nothing that matches. A broken index raises SearchError instead, so
"no results" and "search is down" are never confused.
"""

import sqlite3
import time

from . import index
from .index import canonical_url  # noqa: F401  (monitors compare results by it)


class SearchError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def enabled():
    """Names of the search engines in use, for health checks."""
    return ["bidready"]


def search(query, limit=10):
    """-> {query, results, warnings, ms}; raises SearchError."""
    query = (query or "").strip()
    if not query:
        raise SearchError("bad_request", "query is empty")
    if len(query) > 400:
        raise SearchError("bad_request", "query is longer than 400 characters")
    try:
        limit = max(1, min(int(limit or 10), 50))
    except (TypeError, ValueError):
        raise SearchError("bad_request", "limit must be a number")
    t0 = time.perf_counter()
    try:
        results = index.query(query, limit)
    except sqlite3.Error as e:
        raise SearchError("index_failed", f"the search index could not be read: {type(e).__name__}") from e
    return {"query": query, "results": results, "warnings": [], "ms": int((time.perf_counter() - t0) * 1000)}


def search_many(queries, **opts):
    """-> [(query, result | None, error | None)] in query order."""
    out = []
    for q in queries:
        try:
            out.append((q, search(q, **opts), None))
        except SearchError as e:
            out.append((q, None, str(e)))
    return out
