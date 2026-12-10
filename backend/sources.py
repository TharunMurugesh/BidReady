"""Where real tender documents come from.

- GeM BidPlus public search (the same endpoint the bidplus.gem.gov.in "All Bids" page calls) lists open bids.
- GeM bid documents are public PDFs at /showbidDocument/<id>; we download them directly.
- The BidReady Web API (webapi/) searches our own tender index and reads non-PDF tender pages.
Every call returns timings so the pipeline can show what really happened.
"""

import http.client
import http.cookiejar
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

GEM = "https://bidplus.gem.gov.in"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) BidReady/1.0 (+eligibility pre-screen)"


class SourceError(Exception):
    pass


def gem_document_url(doc_id):
    return f"{GEM}/showbidDocument/{int(doc_id)}"


def gem_doc_id(url):
    m = re.search(r"showbidDocument/(\d+)", url or "")
    return m.group(1) if m else None


def _first(v):
    return v[0] if isinstance(v, list) and v else v


def search_gem_bids(keyword, page=1, sort="Bid-End-Date-Latest", timeout=30):
    """Open (ongoing) GeM bids matching a keyword. -> {"total", "bids": [...], "ms"}"""
    t0 = time.perf_counter()
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    opener.addheaders = [("User-Agent", UA), ("X-Requested-With", "XMLHttpRequest"), ("Referer", GEM + "/all-bids")]
    try:
        html = opener.open(GEM + "/all-bids", timeout=timeout).read().decode("utf-8", "ignore")
        token = re.search(r"'csrf_bd_gem_nk':\s*'([0-9a-f]+)'", html)
        if not token:
            raise SourceError("GeM search page changed: no CSRF token found")
        payload = {"param": {"searchBid": keyword, "searchType": "fullText"},
                   "filter": {"bidStatusType": "ongoing_bids", "byType": "all", "highBidValue": "",
                              "byEndDate": {"from": "", "to": ""}, "sort": sort}}
        if page and page > 1:
            payload["page"] = page
        body = urllib.parse.urlencode({"payload": json.dumps(payload), "csrf_bd_gem_nk": token.group(1)}).encode()
        data = json.loads(opener.open(GEM + "/all-bids-data", data=body, timeout=timeout).read())
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:
        # OSError covers TimeoutError and a dropped connection (GeM closes it on servers it blocks)
        raise SourceError(f"GeM search failed: {type(e).__name__}: {e}") from e
    if data.get("code") != 200:
        raise SourceError(f"GeM search returned code {data.get('code')}")
    resp = data["response"]["response"]
    bids = []
    for d in resp.get("docs", []):
        doc_id = str(_first(d.get("b_id")) or d.get("id"))
        bids.append({
            "doc_id": doc_id,
            "bid": _first(d.get("b_bid_number")),
            "items": _first(d.get("b_category_name")) or "",
            "ministry": _first(d.get("ba_official_details_minName")),
            "department": _first(d.get("ba_official_details_deptName")),
            "quantity": _first(d.get("b_total_quantity")),
            "start": _first(d.get("final_start_date_sort")),
            "end": _first(d.get("final_end_date_sort")),
            "url": gem_document_url(doc_id),
        })
    from . import indexing
    indexing.remember(indexing.gem_docs(bids))
    return {"total": resp.get("numFound", 0), "bids": bids, "ms": int((time.perf_counter() - t0) * 1000)}


def download(url, timeout=40, max_bytes=15_000_000):
    """-> {"bytes", "content_type", "ms", "final_url"}; raises SourceError."""
    t0 = time.perf_counter()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/pdf,*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(max_bytes + 1)
            ctype = r.headers.get("Content-Type", "")
            final = r.geturl()
    except urllib.error.HTTPError as e:
        raise SourceError(f"HTTP {e.code} from {urllib.parse.urlparse(url).netloc}") from e
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise SourceError(f"could not reach {urllib.parse.urlparse(url).netloc}: {e}") from e
    if len(data) > max_bytes:
        raise SourceError("document is larger than 15 MB")
    if not data:
        raise SourceError("the source returned an empty body")
    return {"bytes": data, "content_type": ctype, "ms": int((time.perf_counter() - t0) * 1000), "final_url": final}


def web_search(query, limit=10, timeout=None):
    """Search the BidReady Web API's own tender index. -> {"results": [{title, url, snippet, site_name, date, position}], "ms"}"""
    from webapi import client
    try:
        res = client.search(query, limit=limit)
    except client.WebAPIError as e:
        raise SourceError(f"Web search failed: {e}") from e
    return {"results": res.get("results") or [], "ms": res.get("ms", 0), "warnings": res.get("warnings") or []}


def web_search_many(queries, limit=10):
    """Several web searches in parallel. -> [(query, {"results", "ms"} | None, error | None)] in query order."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, min(len(queries), 8))) as pool:
        futures = [(q, pool.submit(web_search, q, limit)) for q in queries]
    out = []
    for q, f in futures:
        try:
            out.append((q, f.result(), None))
        except SourceError as e:
            out.append((q, None, str(e)))
    return out


def web_fetch(url, timeout=None, render="auto", wait_for=None, fresh=False, method="GET", body=None, headers=None):
    """A web page (as markdown) or a JSON endpoint via the BidReady Web API.
    -> {"text", "title", "ms", "rendered", "cached", "final_url", "data"}; raises SourceError."""
    from webapi import client
    try:
        res = client.fetch(url, render=render, wait_for=wait_for, fresh=fresh, method=method, body=body, headers=headers)
    except client.WebAPIError as e:
        raise SourceError(f"Web fetch failed: {e}") from e
    return {"text": res.get("text") or "", "title": res.get("title") or "", "ms": res.get("ms", 0),
            "rendered": bool(res.get("rendered")), "cached": bool(res.get("cached")), "final_url": res.get("final_url"),
            "data": res.get("data")}
