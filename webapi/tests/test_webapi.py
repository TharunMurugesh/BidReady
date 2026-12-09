"""Web API tests. No network: search providers and the HTTP transport are fakes, the database is a temp file.
Run: python -m pytest webapi/tests -q
"""

import json
import time
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from webapi import app as app_mod, cache, client, config, cron, fetch, htmlmd, monitors, netguard, search, store


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "t.sqlite3"))
    monkeypatch.setattr(config, "API_KEYS", [])
    monkeypatch.setattr(config, "BROWSER", "off")
    monkeypatch.delenv("WEBAPI_URL", raising=False)
    search._cache.clear()
    search._provider_cache.clear()
    fetch._cache.clear()
    app_mod._hits.clear()
    yield


# ---------------------------------------------------------------- html -> markdown

PORTAL = """<html><head><title>eProcurement System</title><script>var x = 1;</script></head><body>
<nav style="display:none">hidden menu</nav>
<h2>Latest Tenders</h2>
<table><tr><th>Tender Title</th><th>Reference No.</th><th>Closing Date</th></tr>
<tr><td><a href="/t/1">Supply of 50 Desktop Computers</a></td><td>DIT/2026/HW/114</td><td>12-Nov-2026 03:00 PM</td></tr>
<tr><td>Annual maintenance | UPS</td><td>CRPF/AMC/2</td><td><table><tr><td>30/11/2026</td></tr></table></td></tr>
</table>
<ul><li>One</li><li>Two</li></ul><p>Visit <a href="https://x.gov.in/help">help</a> &amp; FAQ</p></body></html>"""


def test_html_to_markdown_keeps_tables_links_and_drops_chrome():
    title, md = htmlmd.convert(PORTAL, "https://eprocure.gov.in/nggepnic/")
    assert title == "eProcurement System"
    assert "## Latest Tenders" in md
    assert "| Tender Title | Reference No. | Closing Date |" in md
    assert "| [Supply of 50 Desktop Computers](https://eprocure.gov.in/t/1) | DIT/2026/HW/114 | 12-Nov-2026 03:00 PM |" in md
    assert "| Annual maintenance / UPS | CRPF/AMC/2 | 30/11/2026 |" in md  # pipes escaped, nested table flattened
    assert "var x" not in md and "hidden menu" not in md
    assert "- One" in md and "[help](https://x.gov.in/help) & FAQ" in md
    assert htmlmd.links(md)[0] == ("Supply of 50 Desktop Computers", "https://eprocure.gov.in/t/1")


def test_broken_html_does_not_raise():
    title, md = htmlmd.convert("<table><tr><td>a<td>b", "")
    assert "a" in md and "b" in md


# ---------------------------------------------------------------- cron

def test_cron_next_and_validation():
    t = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    assert cron.next_after("30 0 * * *", t) == datetime(2026, 12, 10, 0, 30, tzinfo=timezone.utc)
    assert cron.next_after("*/15 * * * *", t) == datetime(2026, 12, 9, 10, 15, tzinfo=timezone.utc)
    assert cron.next_after("0 9 * * 1", t).weekday() == 0  # Monday
    assert cron.next_after("0 0 1 * *", t) == datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert cron.min_interval_minutes("*/5 * * * *") == 5
    for bad in ["", "* * * *", "61 * * * *", "a * * * *", "0 0 30 2 *"]:
        with pytest.raises(cron.CronError):
            cron.next_after(bad, t)


# ---------------------------------------------------------------- SSRF guard

@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://localhost:8000/", "http://10.0.0.5/x", "http://169.254.169.254/latest",
                                 "http://[::1]/", "file:///etc/passwd", "ftp://example.org/", "http://user:pw@example.org/",
                                 "http://printer.local/"])
def test_private_and_odd_urls_are_blocked(url):
    with pytest.raises(netguard.BlockedURL):
        netguard.check(url)


def test_public_ip_literal_passes():
    assert netguard.check("https://1.1.1.1/").hostname == "1.1.1.1"


# ---------------------------------------------------------------- search

def r(url, title="t", snippet="s"):
    return {"title": title, "url": url, "snippet": snippet, "site_name": "", "date": None}


def fake_providers(monkeypatch, **behaviour):
    """behaviour: name -> list of results | Exception | ("sleep", seconds, results)"""
    calls = []

    def make(name):
        def run(query, limit):
            calls.append((name, query))
            b = behaviour[name]
            if isinstance(b, Exception):
                raise b
            if isinstance(b, tuple):
                time.sleep(b[1])
                return b[2]
            return b
        return run
    monkeypatch.setattr(search, "PROVIDERS", {n: (make(n), lambda: True) for n in behaviour})
    monkeypatch.setattr(config, "SEARCH_PROVIDERS", list(behaviour))
    return calls


def test_merge_interleaves_dedupes_and_boosts_agreement(monkeypatch):
    fake_providers(monkeypatch,
                   a=[r("https://www.tender247.com/x/"), r("https://a.in/2"), r("https://a.in/3")],
                   b=[r("https://b.in/1"), r("http://tender247.com/x?utm_source=z", snippet="longer snippet here")])
    out = search.search('"GEM/2026/B/8096659"')
    urls = [x["url"] for x in out["results"]]
    assert len(urls) == 4 and urls[0] == "https://www.tender247.com/x/"
    top = out["results"][0]
    assert top["providers"] == ["a", "b"] and top["snippet"] == "longer snippet here" and top["position"] == 1
    assert top["site_name"] == "tender247.com"
    assert out["warnings"] == [] and out["cached"] is False


def test_search_is_cached_and_single_flight(monkeypatch):
    calls = fake_providers(monkeypatch, a=[r("https://a.in/1")])
    search.search("laptop tender")
    again = search.search("laptop tender")
    assert again["cached"] is True and len(calls) == 1
    assert search.search("laptop tender", fresh=True)["cached"] is False and len(calls) == 2


def test_one_provider_failing_is_partial_all_failing_is_an_error(monkeypatch):
    fake_providers(monkeypatch, a=RuntimeError("down"), b=[r("https://b.in/1")])
    out = search.search("q1")
    assert len(out["results"]) == 1 and out["warnings"] == ["a failed: RuntimeError"]
    assert search.search("q1")["cached"] is False  # partial answers are not cached
    fake_providers(monkeypatch, a=RuntimeError("down"), b=RuntimeError("down"))
    with pytest.raises(search.SearchError) as e:
        search.search("q2")
    assert e.value.code == "upstream_failed"


def test_deadline_returns_what_arrived(monkeypatch):
    fake_providers(monkeypatch, fast=[r("https://f.in/1")], slow=("sleep", 0.5, [r("https://s.in/1")]))
    t0 = time.perf_counter()
    out = search.search("q3", deadline_ms=150)
    assert time.perf_counter() - t0 < 0.45
    assert [x["url"] for x in out["results"]] == ["https://f.in/1"] and out["providers"]["slow"] == {"error": "timeout"}


def test_no_provider_and_bad_query(monkeypatch):
    monkeypatch.setattr(search, "PROVIDERS", {"a": (lambda q, l: [], lambda: False)})
    monkeypatch.setattr(config, "SEARCH_PROVIDERS", ["a"])
    with pytest.raises(search.SearchError) as e:
        search.search("x")
    assert e.value.code == "no_provider"
    with pytest.raises(search.SearchError):
        search.search("   ")


def test_provider_adapters_normalise(monkeypatch):
    seen = {}

    def handler(request):
        seen[request.url.host] = request
        if request.url.host == "api.search.brave.com":
            return httpx.Response(200, json={"web": {"results": [{"title": "T", "url": "https://x.in/a", "description": "<strong>GEM</strong> bid",
                                                                  "page_age": "2026-11-20T00:00:00", "profile": {"name": "X"}}]}})
        if request.url.host == "google.serper.dev":
            return httpx.Response(200, json={"organic": [{"title": "S", "link": "https://y.in/b", "snippet": "sn", "position": 1}]})
        return httpx.Response(200, json={"results": [{"title": "X", "url": "https://z.in/c", "content": "c", "engine": "bing"}]})
    monkeypatch.setattr(search, "_client", httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(config, "BRAVE_API_KEY", "k1")
    monkeypatch.setattr(config, "SERPER_API_KEY", "k2")
    monkeypatch.setattr(config, "SEARXNG_URL", "http://searxng:8080")
    assert search._brave("q", 10) == [{"title": "T", "url": "https://x.in/a", "snippet": "GEM bid", "site_name": "X", "date": "2026-11-20"}]
    assert seen["api.search.brave.com"].headers["x-subscription-token"] == "k1"
    assert search._serper("q", 10)[0]["url"] == "https://y.in/b"
    assert json.loads(seen["google.serper.dev"].content)["gl"] == "in"
    assert search._searxng("q", 10)[0] == {"title": "X", "url": "https://z.in/c", "snippet": "c", "site_name": "z.in", "date": None}


# ---------------------------------------------------------------- fetch

def mock_web(monkeypatch, routes):
    def handler(request):
        key = (request.method, str(request.url))
        if key not in routes:
            return httpx.Response(404, text="nope")
        status, headers, body = routes[key]
        return httpx.Response(status, headers=headers, content=body if isinstance(body, bytes) else body.encode())
    monkeypatch.setattr(fetch, "_client", httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(netguard, "check", lambda url: None)


def test_fetch_html_json_redirect_and_cache(monkeypatch):
    mock_web(monkeypatch, {
        ("GET", "https://p.gov.in/"): (301, {"location": "/home"}, ""),
        ("GET", "https://p.gov.in/home"): (200, {"content-type": "text/html; charset=utf-8"}, PORTAL),
        ("POST", "https://p.gov.in/feed"): (200, {"content-type": "application/json"}, '{"latestTenders": {"latestTendersList": []}}'),
    })
    a = fetch.fetch_one("https://p.gov.in/")
    assert a["final_url"] == "https://p.gov.in/home" and "| Tender Title |" in a["text"] and a["cached"] is False
    assert fetch.fetch_one("https://p.gov.in/")["cached"] is True
    j = fetch.fetch_one("https://p.gov.in/feed", method="POST", body="1", headers={"Referer": "https://p.gov.in/", "Cookie": "x"})
    assert j["data"] == {"latestTenders": {"latestTendersList": []}} and j["content_type"] == "application/json"


def test_fetch_errors_are_typed(monkeypatch):
    mock_web(monkeypatch, {("GET", "https://p.gov.in/big"): (200, {"content-type": "text/html"}, "x" * 2000)})
    monkeypatch.setattr(config, "FETCH_MAX_BYTES", 1000)
    with pytest.raises(fetch.FetchError) as e:
        fetch.fetch_one("https://p.gov.in/big")
    assert e.value.code == "too_large"
    with pytest.raises(fetch.FetchError) as e:
        fetch.fetch_one("https://p.gov.in/missing")
    assert e.value.code == "http_error"
    with pytest.raises(fetch.FetchError):
        fetch.fetch_one("https://p.gov.in/", method="DELETE")
    results, errors = fetch.fetch_many(["https://p.gov.in/missing", "https://p.gov.in/big"])
    assert results == [] and {x["code"] for x in errors} == {"http_error", "too_large"}


def test_redirect_to_a_private_address_is_refused(monkeypatch):
    def handler(request):
        return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})
    monkeypatch.setattr(fetch, "_client", httpx.Client(transport=httpx.MockTransport(handler)))
    real = netguard.check
    monkeypatch.setattr(netguard, "check", lambda url: None if "example.org" in url else real(url))
    with pytest.raises(fetch.FetchError) as e:
        fetch.fetch_one("https://example.org/")
    assert e.value.code == "blocked_url"


def test_unrendered_shell_detection():
    assert fetch.looks_unrendered('<div id="root"></div>', "Loading")
    assert not fetch.looks_unrendered("<p>x</p>", " ".join(["tender"] * 700))


# ---------------------------------------------------------------- monitors

def test_search_monitor_baseline_then_new_and_changed(monkeypatch):
    feed = {"results": [r("https://a.in/1", "Bid GEM/2026/B/1"), r("https://b.in/2", "listing")]}
    monkeypatch.setattr(search, "search", lambda q, limit=10, fresh=False, **k: {
        "results": [dict(x, position=i) for i, x in enumerate(feed["results"], 1)], "warnings": []})
    data, created = monitors.create("o1", {"type": "search", "name": "BidReady · GEM/2026/B/1",
                                           "config": {"query": '"GEM/2026/B/1"'}, "schedule_cron": "30 0 * * *"})
    assert created and data["run"]["change_detected"] is False and len(data["run"]["results"]) == 2
    mid = data["monitor"]["id"]
    feed["results"] = [r("https://a.in/1", "Bid GEM/2026/B/1 corrigendum"), r("https://b.in/2", "listing"),
                       r("https://c.in/3", "new site")]
    run = monitors.run_now("o1", mid)["run"]
    assert run["new_result_positions"] == [3] and run["changed_positions"] == [1] and run["change_detected"]
    got = monitors.get("o1", mid)
    assert got["last_run"]["id"] == run["id"] and got["run_count"] == 2
    assert len(monitors.runs("o1", mid)["runs"]) == 2
    with pytest.raises(monitors.MonitorError):
        monitors.get("someone-else", mid)  # monitors are private to their key


def test_monitor_create_is_idempotent_and_validated(monkeypatch):
    monkeypatch.setattr(search, "search", lambda *a, **k: {"results": [], "warnings": []})
    body = {"type": "search", "name": "w", "config": {"query": "q"}}
    a, created = monitors.create("o", body, idempotency_key="k1")
    b, created2 = monitors.create("o", body, idempotency_key="k1")
    c, created3 = monitors.create("o", body)
    assert created and not created2 and not created3 and a["monitor"]["id"] == b["monitor"]["id"] == c["monitor"]["id"]
    for bad in [{"type": "x", "name": "n"}, {"name": "", "config": {"query": "q"}}, {"name": "n", "config": {}},
                {"name": "n", "config": {"query": "q"}, "schedule_cron": "* * * * *"},
                {"name": "n", "type": "page", "config": {"url": "http://127.0.0.1/"}},
                {"name": "n", "config": {"query": "q"}, "webhook_url": "http://10.0.0.1/hook"}]:
        with pytest.raises(monitors.MonitorError):
            monitors.create("o", bad)


def test_page_monitor_diff(monkeypatch):
    pages = iter(["Closing: 12-Nov-2026\nRef A", "Closing: 19-Nov-2026\nRef A"])
    monkeypatch.setattr(fetch, "fetch_one", lambda url, **k: (lambda t: {"text": t, "title": "T", "chars": len(t),
                                                                         "sha256": str(hash(t))})(next(pages)))
    monkeypatch.setattr(netguard, "check", lambda url: None)
    data, _ = monitors.create("o", {"type": "page", "name": "p", "config": {"url": "https://p.gov.in/t/1"}})
    run = monitors.run_now("o", data["monitor"]["id"])["run"]
    assert run["change_detected"] and run["snapshot"]["diff"]["added"] == ["Closing: 19-Nov-2026"]
    assert "text" not in run["snapshot"]


def test_tick_runs_only_due_monitors_once(monkeypatch):
    monkeypatch.setattr(search, "search", lambda *a, **k: {"results": [], "warnings": []})
    data, _ = monitors.create("o", {"name": "w", "config": {"query": "q"}})
    mid = data["monitor"]["id"]
    assert monitors.tick()["ran"] == 0
    store.update_monitor(mid, next_run_at="2000-01-01T00:00:00Z")
    assert monitors.tick()["ran"] == 1
    assert monitors.tick()["ran"] == 0  # rescheduled for the next cron time
    monitors.update("o", mid, {"status": "paused"})
    store.update_monitor(mid, next_run_at="2000-01-01T00:00:00Z")
    assert monitors.tick()["ran"] == 0
    assert monitors.delete("o", mid) == {"deleted": True, "id": mid}
    assert monitors.listing("o") == {"monitors": []}


# ---------------------------------------------------------------- HTTP API

def test_api_envelope_auth_and_limits(monkeypatch):
    fake_providers(monkeypatch, a=[r("https://a.in/1")])
    monkeypatch.setattr(config, "API_KEYS", ["secret-1"])
    monkeypatch.setattr(config, "RATE_LIMIT_PER_MIN", 3)
    c = TestClient(app_mod.app)
    assert c.get("/v1/search?query=x").status_code == 401
    res = c.get("/v1/search?query=laptop", headers={"X-API-Key": "secret-1"})
    body = res.json()
    assert res.status_code == 200 and body["status"] == "success" and body["data"]["results"][0]["url"] == "https://a.in/1"
    assert body["request_id"].startswith("req_") and res.headers["x-request-id"] == body["request_id"]
    assert body["usage"]["provider"] == "a"
    c.get("/v1/search?query=laptop", headers={"X-API-Key": "secret-1"})
    c.get("/v1/search?query=laptop", headers={"X-API-Key": "secret-1"})
    limited = c.get("/v1/search?query=laptop", headers={"X-API-Key": "secret-1"})
    assert limited.status_code == 429 and limited.json()["errors"][0]["code"] == "rate_limited"
    assert c.get("/healthz").json()["data"]["auth"] is True


def test_api_fetch_and_monitors(monkeypatch):
    mock_web(monkeypatch, {("GET", "https://p.gov.in/"): (200, {"content-type": "text/html"}, PORTAL)})
    monkeypatch.setattr(search, "search", lambda *a, **k: {"results": [], "warnings": []})
    c = TestClient(app_mod.app)
    f = c.post("/v1/fetch", json={"urls": ["https://p.gov.in/", "https://p.gov.in/missing"]}).json()
    assert f["status"] == "partial" and len(f["data"]["results"]) == 1 and f["data"]["errors"][0]["code"] == "http_error"
    assert c.post("/v1/fetch", json={"urls": []}).status_code == 400
    m = c.post("/v1/monitors", json={"name": "w", "config": {"query": "q"}}, headers={"Idempotency-Key": "a"})
    assert m.status_code == 201
    mid = m.json()["data"]["monitor"]["id"]
    assert c.post("/v1/monitors", json={"name": "w", "config": {"query": "q"}}, headers={"Idempotency-Key": "a"}).status_code == 200
    assert c.post(f"/v1/monitors/{mid}/runs").json()["data"]["run"]["status"] == "success"
    assert c.get(f"/v1/monitors/{mid}/runs").json()["data"]["runs"][0]["trigger"] == "manual"
    assert c.get("/v1/monitors/nope").status_code == 404
    assert c.get("/v1/usage").json()["data"]["totals"]["fetch"] == 1
    assert c.delete(f"/v1/monitors/{mid}").json()["data"]["deleted"] is True


def test_cron_tick_needs_the_secret(monkeypatch):
    monkeypatch.setattr(config, "CRON_SECRET", "cs")
    monkeypatch.setattr(config, "API_KEYS", ["k"])
    c = TestClient(app_mod.app)
    assert c.get("/v1/cron/tick").status_code == 401
    assert c.get("/v1/cron/tick", headers={"Authorization": "Bearer cs"}).json()["data"] == {"ran": 0, "changes": 0, "failed": 0}


# ---------------------------------------------------------------- client (in-process mode)

def test_client_local_mode_maps_errors(monkeypatch):
    fake_providers(monkeypatch, a=[r("https://a.in/1")])
    assert client.mode() == "local"
    assert client.search("q")["results"][0]["url"] == "https://a.in/1"
    with pytest.raises(client.WebAPIError) as e:
        client.monitors("GET", "/v1/monitors/nope")
    assert e.value.status == 404
    monkeypatch.setattr(search, "search", lambda *a, **k: {"results": [], "warnings": []})
    created = client.monitors("POST", "/v1/monitors", {"name": "w", "config": {"query": "q"}})
    assert client.monitors("GET", "/v1/monitors")["monitors"][0]["id"] == created["monitor"]["id"]


def test_cache_single_flight_shares_one_call():
    import threading
    c, calls = cache.TTLCache(), []

    def slow():
        calls.append(1)
        time.sleep(0.1)
        return "v"
    out = []
    ts = [threading.Thread(target=lambda: out.append(c.get_or_compute("k", 60, slow))) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(calls) == 1 and all(v == "v" for v, _ in out)
