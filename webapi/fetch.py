"""Fetch: read a web page (or PDF) and return clean text.

Fast path: one pooled HTTP client (keep-alive, compression), redirects followed by hand so every hop passes the
SSRF guard, HTML converted to markdown in-process. Pages that come back as an empty JavaScript shell (the new
GePNIC portals, single-page apps) are rendered once in a shared headless Chromium when Playwright is installed.
"""

import hashlib
import io
import json
import queue
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse

import httpx

from . import config, htmlmd, netguard
from .cache import TTLCache


class FetchError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


_client = None
_client_lock = threading.Lock()
_host_slots = {}
_cache = TTLCache(max_items=500)
_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="fetch")


def client():
    global _client
    with _client_lock:
        if _client is None:
            _client = httpx.Client(
                follow_redirects=False, timeout=httpx.Timeout(config.FETCH_TIMEOUT_S, connect=8),
                limits=httpx.Limits(max_connections=64, max_keepalive_connections=32, keepalive_expiry=60),
                headers={"User-Agent": config.USER_AGENT, "Accept-Language": "en-IN,en;q=0.9",
                         "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8"})
        return _client


def _slot(host):
    with _client_lock:
        s = _host_slots.get(host)
        if s is None:
            s = _host_slots[host] = threading.BoundedSemaphore(config.FETCH_PER_HOST)
        return s


SAFE_HEADERS = {"referer", "accept", "content-type", "accept-language", "x-requested-with", "origin"}


def http_get(url, max_redirects=5, accept=None, method="GET", body=None, headers=None, user_agent=None):
    """-> (final_url, status, content_type, bytes). Raises FetchError. Only allow-listed request headers are sent."""
    cur = url
    for _ in range(max_redirects + 1):
        try:
            netguard.check(cur)
        except netguard.BlockedURL as e:
            raise FetchError("blocked_url", str(e)) from e
        host = urlparse(cur).hostname or ""
        with _slot(host):
            try:
                h = {k: v for k, v in (headers or {}).items() if k.lower() in SAFE_HEADERS}
                if accept:
                    h["Accept"] = accept
                if user_agent:
                    h["User-Agent"] = user_agent
                content = body.encode() if isinstance(body, str) else body
                with client().stream(method, cur, headers=h or None, content=content) as r:
                    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                        cur = urljoin(cur, r.headers["location"])
                        if r.status_code in (301, 302, 303):
                            method, content = "GET", None
                        continue
                    chunks, size = [], 0
                    for chunk in r.iter_bytes():
                        size += len(chunk)
                        if size > config.FETCH_MAX_BYTES:
                            raise FetchError("too_large", f"larger than {config.FETCH_MAX_BYTES // 1_000_000} MB")
                        chunks.append(chunk)
                    return str(r.url), r.status_code, r.headers.get("content-type", ""), b"".join(chunks)
            except httpx.TimeoutException as e:
                raise FetchError("timeout", f"{host} did not answer in time") from e
            except httpx.HTTPError as e:
                raise FetchError("network_error", f"could not reach {host}: {type(e).__name__}") from e
    raise FetchError("too_many_redirects", "more than 5 redirects")


def _decode(raw, ctype):
    m = re.search(r"charset=([\w-]+)", ctype or "", re.I)
    if not m:
        m = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", raw[:4096], re.I)
    enc = (m.group(1).decode() if isinstance(m.group(1), bytes) else m.group(1)) if m else "utf-8"
    try:
        return raw.decode(enc, "replace")
    except LookupError:
        return raw.decode("utf-8", "replace")


def pdf_text(raw):
    """-> (title, text with a '## Page n' heading per page)"""
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(raw))
        pages = [(p.extract_text() or "").strip() for p in reader.pages]
        title = ((reader.metadata or {}).get("/Title") or "") if reader.metadata else ""
    except Exception as e:
        raise FetchError("unreadable_pdf", f"PDF could not be read: {type(e).__name__}") from e
    return str(title), "\n\n".join(f"## Page {i}\n\n{t}" for i, t in enumerate(pages, 1))


_SPA_HINTS = re.compile(r"enable javascript|<div id=[\"'](root|app|__next)[\"']>\s*</div>|ng-app|ng-version|"
                        r"window\.__NUXT__|data-reactroot|http-equiv=[\"']refresh", re.I)


def looks_unrendered(html, markdown):
    """True when the static HTML is a script-driven shell: very little readable text, or SPA markers."""
    words = len(re.findall(r"\w{3,}", markdown or ""))
    return words < 120 or (words < 600 and bool(_SPA_HINTS.search(html or "")))


# ---------------------------------------------------------------- browser rendering (optional)

class _Browser:
    """One Chromium for the whole process, driven from its own thread (Playwright's sync API is single-threaded)."""

    def __init__(self):
        self.q = queue.Queue()
        self.thread = None
        self.available = None
        self.lock = threading.Lock()

    def check(self):
        if config.BROWSER == "off":
            return False
        if self.available is None:
            try:
                import playwright.sync_api  # noqa: F401
                self.available = True
            except ImportError:
                self.available = False
        return self.available

    def _run(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
            ctx = browser.new_context(user_agent=config.USER_AGENT, java_script_enabled=True, locale="en-IN")
            def guard(route):
                req = route.request
                if req.resource_type in ("image", "media", "font"):
                    return route.abort()
                try:
                    netguard.check(req.url)  # every request the page makes, redirects included, must be public
                except netguard.BlockedURL:
                    return route.abort()
                return route.continue_()

            ctx.route("**/*", guard)
            while True:
                job = self.q.get()
                if job is None:
                    break
                url, wait_for, timeout_s, box, done = job
                page = None
                try:
                    netguard.check(url)
                    page = ctx.new_page()
                    page.goto(url, wait_until="domcontentloaded", timeout=timeout_s * 1000)
                    if wait_for:
                        page.wait_for_selector(wait_for, timeout=timeout_s * 1000)
                    else:
                        try:
                            page.wait_for_load_state("networkidle", timeout=min(8, timeout_s) * 1000)
                        except Exception:
                            pass
                    box["url"], box["html"] = page.url, page.content()
                except Exception as e:
                    box["error"] = f"{type(e).__name__}: {str(e)[:160]}"
                finally:
                    if page:
                        try:
                            page.close()
                        except Exception:
                            pass
                    done.set()
            browser.close()

    def render(self, url, wait_for=None, timeout_s=None):
        timeout_s = timeout_s or config.BROWSER_TIMEOUT_S
        with self.lock:
            if not self.thread or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._run, name="browser", daemon=True)
                self.thread.start()
        box, done = {}, threading.Event()
        self.q.put((url, wait_for, timeout_s, box, done))
        if not done.wait(timeout_s + 10):
            raise FetchError("render_timeout", "the browser did not finish in time")
        if "error" in box:
            raise FetchError("render_failed", box["error"])
        return box["url"], box["html"]


browser = _Browser()


# ---------------------------------------------------------------- public

def fetch_one(url, fmt="markdown", render="auto", wait_for=None, include_links=False, max_chars=200_000, fresh=False,
              method="GET", body=None, headers=None):
    """-> {url, final_url, status, title, text, content_type, rendered, ms, cached, sha256, data?, links?}; raises FetchError.
    method/body/headers read JSON endpoints that pages load their data from (POST allowed; no cookies are kept)."""
    method = (method or "GET").upper()
    if method not in ("GET", "POST"):
        raise FetchError("bad_request", "method must be GET or POST")
    if body is not None and len(body) > 20_000:
        raise FetchError("bad_request", "body is larger than 20 KB")
    if fmt not in ("markdown", "text", "html"):
        raise FetchError("bad_request", "format must be markdown, text or html")
    if render not in ("auto", "always", "never"):
        raise FetchError("bad_request", "render must be auto, always or never")
    key = f"{method}|{url}|{body}|{sorted((headers or {}).items())}|{fmt}|{render}|{wait_for}|{include_links}|{max_chars}"

    def compute():
        t0 = time.perf_counter()
        rendered, html, ctype, status = False, None, "", 200
        final = url
        if render == "always":
            if not browser.check():
                raise FetchError("render_unavailable", "browser rendering is not installed on this server")
            final, html = browser.render(url, wait_for)
            ctype, rendered = "text/html", True
        else:
            final, status, ctype, raw = http_get(url, method=method, body=body, headers=headers)
            if status >= 400:
                raise FetchError("http_error", f"HTTP {status} from {urlparse(final).hostname}")
            if "pdf" in ctype.lower() or raw[:5] == b"%PDF-":
                title, text = pdf_text(raw)
                return _result(url, final, status, title, text, "application/pdf", False, t0, include_links, max_chars)
            if "html" not in ctype.lower() and not raw.lstrip()[:15].lower().startswith((b"<!doctype", b"<html")):
                text = _decode(raw, ctype)
                out = _result(url, final, status, "", text, ctype, False, t0, include_links, max_chars)
                if "json" in ctype.lower() or text.lstrip()[:1] in ("{", "["):
                    try:
                        out["data"] = json.loads(text)
                        out["content_type"] = "application/json"
                    except ValueError:
                        pass
                return out
            html = _decode(raw, ctype)
            title, md = htmlmd.convert(html, final)
            if render == "auto" and (wait_for or looks_unrendered(html, md)) and browser.check():
                try:
                    final, html = browser.render(final, wait_for)
                    rendered = True
                except FetchError:
                    pass  # keep the static read
        title, md = htmlmd.convert(html, final)
        if fmt == "html":
            text = html
        elif fmt == "text":
            text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", md).replace("**", "")
        else:
            text = md
        return _result(url, final, status, title, text, ctype or "text/html", rendered, t0, include_links, max_chars,
                       md_for_links=md)

    ttl = 0 if fresh else config.FETCH_CACHE_SECONDS
    if fresh:
        value, cached = compute(), False
    else:
        value, cached = _cache.get_or_compute(key, ttl, compute)
    return dict(value, cached=cached)


def _result(url, final, status, title, text, ctype, rendered, t0, include_links, max_chars, md_for_links=None):
    truncated = len(text) > max_chars
    out = {"url": url, "final_url": final, "status": "success", "http_status": status, "title": title,
           "text": text[:max_chars], "truncated": truncated, "content_type": ctype.split(";")[0].strip(),
           "rendered": rendered, "chars": min(len(text), max_chars),
           "sha256": hashlib.sha256(text.encode("utf-8", "ignore")).hexdigest(),
           "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "ms": int((time.perf_counter() - t0) * 1000)}
    if include_links:
        out["links"] = [{"text": t, "url": u} for t, u in htmlmd.links(md_for_links or text)][:500]
    return out


def fetch_many(urls, **opts):
    """Fetch several URLs in parallel. -> (results, errors); one URL failing never fails the others."""
    futures = {u: _pool.submit(fetch_one, u, **opts) for u in dict.fromkeys(urls)}
    results, errors = [], []
    for u, f in futures.items():
        try:
            results.append(f.result())
        except FetchError as e:
            errors.append({"url": u, "code": e.code, "error": str(e)})
        except Exception as e:
            errors.append({"url": u, "code": "internal_error", "error": f"{type(e).__name__}"})
    return results, errors
