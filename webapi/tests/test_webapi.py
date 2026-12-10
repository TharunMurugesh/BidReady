"""Web API tests. No network: the HTTP transport is a fake, the database is a temp file.
Run: python -m pytest webapi/tests -q
"""

import json
import time
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from webapi import app as app_mod, cache, client, config, crawler, cron, fetch, htmlmd, index, monitors, netguard, search, store


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "t.sqlite3"))
    monkeypatch.setattr(config, "API_KEYS", [])
    monkeypatch.setattr(config, "BROWSER", "off")
    monkeypatch.delenv("WEBAPI_URL", raising=False)
    monkeypatch.setattr(config, "CRAWL_SOURCES", [])
    monkeypatch.setattr(index, "SEED", tmp_path / "no-seed.jsonl")
    index._seeded.clear()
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

def bid(number="GEM/2026/B/8096659", title="Laptop and Desktop Computers", closes="2099-01-10", **kw):
    return dict({"key": f"gem:{number}", "url": f"https://bidplus.gem.gov.in/showbidDocument/{number[-7:]}", "ref": number,
                 "title": title, "kind": "tender", "closes": closes, "text": "Indian Army. Quantity 7"}, **kw)


def test_index_finds_bid_numbers_words_and_word_forms():
    index.add([bid(), bid("GEM/2026/B/80966599", "Printer"), bid("GEM/2026/B/1111111", "Network Switches")])
    found = search.search('"GEM/2026/B/8096659"')["results"]
    assert [x["title"] for x in found] == ["Laptop and Desktop Computers"]  # a longer serial is another bid
    assert found[0]["position"] == 1 and found[0]["site_name"] == "bidplus.gem.gov.in"
    assert found[0]["snippet"].startswith("Submission deadline 10 Jan 2099.") and "GEM/2026/B/8096659" in found[0]["snippet"]
    assert search.search("switch tender")["results"][0]["title"] == "Network Switches"
    assert search.search('"GEM/2026/B" laptop tender')["results"][0]["title"] == "Laptop and Desktop Computers"
    # words after a quoted bid number rank; they do not hide the bid
    assert len(search.search('"GEM/2026/B/8096659" corrigendum OR extension')["results"]) == 1
    assert search.search("zeppelin tender")["results"] == []


def test_index_site_filter_exclusion_and_open_first():
    index.add([bid("GEM/2020/B/1", "Laptop old", "2020-01-01"), bid("GEM/2026/B/2", "Laptop open"),
               {"url": "https://x.gov.in/a", "title": "Laptop elsewhere"}])
    assert [x["title"] for x in search.search("laptop")["results"]][-1] == "Laptop old"
    assert [x["title"] for x in search.search("laptop site:x.gov.in")["results"]] == ["Laptop elsewhere"]
    assert [x["title"] for x in search.search("laptop -elsewhere -old")["results"]] == ["Laptop open"]


@pytest.mark.parametrize("q", ['"', '""', "AND", "a OR", "NEAR(x", "*", "x:y", "-", "'; DROP TABLE docs;--", "\u0932\u0948\u092a\u091f\u0949\u092a"])
def test_odd_queries_never_break_the_index(q):
    assert search.search(q)["results"] == []


def test_a_moved_closing_date_is_remembered():
    index.add([bid(closes="2099-01-10")])
    assert index.add([bid(closes="2099-01-20")])["moved"] == 1
    assert index.add([bid(closes="2099-01-20")])["moved"] == 0
    s = search.search('"GEM/2026/B/8096659"')["results"][0]["snippet"]
    assert s.startswith("Submission deadline 20 Jan 2099 (extended; it was 10 Jan 2099).")
    index.add([bid(closes="2099-01-05")])
    assert "brought forward" in search.search('"GEM/2026/B/8096659"')["results"][0]["snippet"]


def test_index_refuses_bad_documents_and_prunes_old_ones():
    assert index.add([{"title": "x"}, {"url": "javascript:alert(1)", "title": "x"}, "nope", {"url": "https://a.in"}])["skipped"] == 4
    index.add([bid("GEM/2020/B/1", closes="2020-01-01"), bid()])
    assert index.prune() == 1 and index.stats()["documents"] == 1


def test_seed_never_overwrites_what_was_seen_later(tmp_path, monkeypatch):
    seed = tmp_path / "seed.jsonl"
    seed.write_text(json.dumps(bid(closes="2099-01-01")) + "\n" + json.dumps(bid("GEM/2026/B/2")) + "\n")
    monkeypatch.setattr(index, "SEED", seed)
    index._seeded.clear()
    index.add([bid(closes="2099-01-20")])
    assert index.stats()["documents"] == 2 and index.stats()["closing_date_changes"] == 0
    assert search.search('"GEM/2026/B/8096659"')["results"][0]["closes"] == "2099-01-20"


def test_bad_query():
    for q in ["   ", "x" * 401]:
        with pytest.raises(search.SearchError):
            search.search(q)


# ---------------------------------------------------------------- crawler

ROBOTS = """User-agent: GPTBot
User-agent: BadBot
Disallow: /

User-agent: *
Crawl-delay: 6
Allow: /
Disallow: /tender/*/t/
Disallow: /*?*
Disallow: /x.pdf$
Sitemap: https://s.in/sitemap.xml
"""


def test_robots_rules():
    rb = crawler.Robots(ROBOTS)
    assert rb.allows("https://s.in/tender/1/") and not rb.allows("https://s.in/tender/1/t/9")
    assert not rb.allows("https://s.in/a?b=1") and not rb.allows("https://s.in/x.pdf") and rb.allows("https://s.in/x.pdfs")
    assert rb.delay == 6 and rb.sitemaps == ["https://s.in/sitemap.xml"]
    assert not crawler.Robots("User-agent: *\nAllow: /\n\nUser-agent: bidreadybot\nDisallow: /").allows("https://s.in/")
    assert not crawler.Robots("User-agent: *\nContent-Signal: search=no\nAllow: /").allows("https://s.in/")
    assert crawler.Robots("").allows("https://s.in/anything")


def site(monkeypatch, routes):
    mock_web(monkeypatch, routes)
    monkeypatch.setattr(crawler, "_wait", lambda *a: None)
    crawler._robots.clear()


def html_page(title, desc="", extra=""):
    return (200, {"content-type": "text/html"}, f'<html><head><title>{title}</title><meta content="{desc}" name="description">{extra}</head>')


def test_crawl_site_reads_only_what_it_may(monkeypatch):
    sm = "".join(f"<url><loc>https://s.in{p}</loc><lastmod>2026-12-0{i}</lastmod></url>" for i, p in
                 enumerate(["/a", "/tender/1/t/2", "/hidden", "/wall"], 1)) + "<url><loc>https://other.in/z</loc></url>"
    site(monkeypatch, {
        ("GET", "https://s.in/robots.txt"): (200, {}, ROBOTS),
        ("GET", "https://s.in/sitemap.xml"): (200, {}, sm),
        ("GET", "https://s.in/a"): html_page("Switches GEM/2026/B/8096659", "EMD 3 L. Deadline is 21 Dec 2099"),
        ("GET", "https://s.in/tender/1/t/2"): html_page("Not allowed"),
        ("GET", "https://s.in/hidden"): html_page("Hidden", extra='<meta name="robots" content="noindex">'),
        ("GET", "https://s.in/wall"): html_page("Just a moment..."),
        ("GET", "https://other.in/z"): html_page("Other host"),
    })
    monkeypatch.setattr(config, "CRAWL_SITES", ["s.in"])
    out = crawler.run("s.in")
    assert out["added"] == 1 and "error" not in out
    hit = search.search('"GEM/2026/B/8096659"')["results"][0]
    assert hit["url"] == "https://s.in/a" and hit["closes"] == "2099-12-21"
    assert crawler.run("s.in")["added"] == 0


def test_unreachable_robots_means_no_crawling(monkeypatch):
    site(monkeypatch, {("GET", "https://s.in/robots.txt"): (503, {}, "")})
    assert "does not allow" in crawler.run("s.in")["error"]


def test_portal_feed_and_gem_listing_become_documents():
    feed = {"latestTenders": {"latestTendersList": [{"id": 5, "tenderTitle": "UPS AMC", "referenceNo": "R/1", "closingDate": "12-Dec-2099 03:00 PM"}]},
            "latestCorregendum": {"latestCorregendumList": [{"id": 6, "corrigendumTitle": "Road", "referenceNo": "R/2",
                                                              "corrigendumType": "Date", "closingDate": "1-Jan-2099"}]}}
    docs = crawler.gepnic_docs("tn", feed)
    assert [(d["kind"], d["closes"]) for d in docs] == [("tender", "2099-12-12"), ("corrigendum", "2099-01-01")]
    assert len({d["url"] for d in docs}) == 2 and crawler.gepnic_docs("tn", {"x": 1}) is None
    rows = [{"b_id": [9], "b_bid_number": ["GEM/2026/B/9"], "b_category_name": ["Laptops"], "final_end_date_sort": ["2099-01-02T10:00:00Z"]},
            {"b_id": ["x/../1"], "b_bid_number": ["GEM/2026/B/8"]}]
    d = crawler.gem_docs(rows)
    assert len(d) == 1 and d[0]["url"].endswith("/showbidDocument/9") and index.add(d)["added"] == 1


def test_crawler_tick_runs_each_due_source_once(monkeypatch):
    monkeypatch.setattr(config, "CRAWL_SOURCES", ["tn", "unknown"])
    monkeypatch.setattr(crawler, "crawl_gepnic", lambda s: (_ for _ in ()).throw(crawler.CrawlError("down")))
    assert crawler.tick()[0]["error"] == "down"  # a failing source is reported and waits for its next turn
    assert crawler.tick() == []
    assert crawler.status()[0]["error"] == "down"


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

def r(url, title="t", snippet="s"):
    return {"title": title, "url": url, "snippet": snippet, "site_name": "", "date": None}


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
    index.add([{"url": "https://a.in/1", "title": "Laptop"}])
    monkeypatch.setattr(config, "API_KEYS", ["secret-1"])
    monkeypatch.setattr(config, "RATE_LIMIT_PER_MIN", 3)
    c = TestClient(app_mod.app)
    assert c.get("/v1/search?query=x").status_code == 401
    res = c.get("/v1/search?query=laptop", headers={"X-API-Key": "secret-1"})
    body = res.json()
    assert res.status_code == 200 and body["status"] == "success" and body["data"]["results"][0]["url"] == "https://a.in/1"
    assert body["request_id"].startswith("req_") and res.headers["x-request-id"] == body["request_id"]
    assert body["usage"]["provider"] == "bidready"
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
    assert c.get("/v1/cron/tick", headers={"Authorization": "Bearer cs"}).json()["data"] == {"ran": 0, "changes": 0, "failed": 0, "crawled": []}


def test_only_index_keys_may_add_documents(monkeypatch):
    c = TestClient(app_mod.app)
    body = {"documents": [bid()]}
    monkeypatch.setattr(config, "API_KEYS", ["reader", "writer"])
    monkeypatch.setattr(config, "INDEX_KEYS", ["writer"])
    assert c.post("/v1/index", json=body).status_code == 401
    assert c.post("/v1/index", json=body, headers={"X-API-Key": "reader"}).status_code == 403
    assert c.post("/v1/index", json=body, headers={"X-API-Key": "writer"}).json()["data"]["added"] == 1
    assert c.get("/v1/index", headers={"X-API-Key": "reader"}).json()["data"]["documents"] == 1
    assert c.post("/v1/index", json={"documents": []}, headers={"X-API-Key": "writer"}).status_code == 400


# ---------------------------------------------------------------- client (in-process mode)

def test_client_local_mode_maps_errors(monkeypatch):
    assert client.add_documents([{"url": "https://a.in/1", "title": "Laptop"}])["added"] == 1
    assert client.mode() == "local"
    assert client.search("laptop")["results"][0]["url"] == "https://a.in/1"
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
