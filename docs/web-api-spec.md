# BidReady Web API: Specification

Version 1.1 · 10 Dec 2026 · code in `webapi/` · proprietary (see `LICENSE`); replaces TinyFish Search, Fetch and Monitors

## 1. Purpose and boundary

The Web API gives BidReady (and any other client) three things: **search** our own tender index, **fetch** pages, PDFs and JSON endpoints as clean text, and **monitor** a search or a page for changes. It owns no eligibility logic. Search uses no outside search engine: the crawler, index and ranking are ours.

```text
Web API:    crawl, index, search, fetch, render, extract text, monitor, detect changes
BidReady:   tender normalisation, PDF evidence validation, supplier matching,
            deterministic rules, eligibility verdicts, audit trail, UI
```

Rules that stay with BidReady:

- Search results are discovery evidence only and never change an eligibility verdict.
- External results count only when they name the exact bid number; BidReady checks this itself.
- The official GeM PDF is the source of truth. GeM PDFs and GeM search are read by BidReady's own code (`backend/sources.py`), not through the Web API.

## 2. Where BidReady uses it

| BidReady feature | Web API call | Module |
|---|---|---|
| Update check on every assessment (other listings, corrigendum, extension, cancellation, date mismatch) | 2 searches | `backend/signals.py` |
| Matching tenders for a supplier (bid numbers in the index, then confirmed on GeM) | up to 4 searches | `backend/matching.py` |
| Tender search tab (discovery beyond GeM) | 1 search | `backend/main.py` `/api/live-search` |
| Other portals (CPPP, Central eTenders, Maharashtra, Tamil Nadu) | 1 fetch of the portal's JSON feed (POST); rendered page as fallback | `backend/portals.py` |
| Feeding the index: every GeM bid and portal tender BidReady reads | `POST /v1/index`, in the background | `backend/indexing.py` |
| Bid watch | 1 search monitor per bid, daily at 06:00 IST, plus BidReady's own GeM closing-date check | `backend/monitor.py` |

BidReady talks to the API only through `webapi/client.py`:

- `WEBAPI_URL` **unset**: the engine runs in-process. No network hop, which makes this the fastest mode for one server.
- `WEBAPI_URL` **set**: HTTP calls to that deployment with `X-API-Key: $WEBAPI_KEY`.

## 3. Conventions

**Base path** `/v1`. JSON in, JSON out.

**Authentication.** `X-API-Key: <key>` (or `Authorization: Bearer <key>`). Keys come from `WEBAPI_KEYS` (comma-separated). Keys are never stored. Each key's identity is a hash of the key, and monitors and usage are private to it. With no keys configured the API is open; use that for local development only.

**Envelope.** Every response, success or failure:

```json
{
  "request_id": "req_3f9c2a1b7e4d5c60",
  "status": "success",
  "data": {},
  "warnings": [],
  "errors": [],
  "usage": {"provider": "bidready", "cached": false, "duration_ms": 4}
}
```

| `status` | Meaning |
|---|---|
| `success` | Everything asked for was done. |
| `partial` | Some URLs failed; `data` holds what succeeded and `warnings`/`errors` say what did not. |
| `failed` | Nothing usable; `errors[0].code` says why. |

`X-Request-Id` is echoed (or generated) on every response.

**Error codes.**

| HTTP | `code` | When |
|---|---|---|
| 400 | `bad_request` | Invalid input (empty query, bad cron, private URL, too many URLs) |
| 401 | `unauthorized` | Missing or wrong API key |
| 403 | `forbidden` | This key may not add documents to the index |
| 404 | `not_found` | Unknown monitor, or one owned by another key |
| 422 | `bad_request` | Body failed schema validation |
| 429 | `rate_limited` | More than `WEBAPI_RATE_LIMIT_PER_MIN` requests a minute for this key (fetch counts one per URL; monitor create and run count two) |
| 429 | `limit_reached` | More than `WEBAPI_MAX_MONITORS_PER_KEY` active monitors |
| 502 | `upstream_failed` | Every URL of a fetch failed |
| 503 | `index_failed` | The search index could not be read |
| 500 | `internal_error` | Unexpected; details are logged, not returned |

## 4. Search

```http
GET  /v1/search?query=<q>&limit=10
POST /v1/search   {"query": "...", "limit": 10}
```

`query` is 1-400 characters; `limit` is 1-50 (default 10).

| Syntax | Meaning |
|---|---|
| `"GEM/2026/B/8096659"` | Exact phrase, always required. A bid number never matches a longer one. |
| `corrigendum OR extension` | Either word |
| `laptop -refurbished` | Exclude a word |
| `site:eprocure.gov.in` | One site only |

```json
{
  "query": "\"GEM/2026/B/8096659\"",
  "results": [
    {"position": 1, "title": "Core Switch, Distribution Switch", "kind": "tender", "closes": "2026-11-23",
     "url": "https://bidplus.gem.gov.in/showbidDocument/9958123", "site_name": "bidplus.gem.gov.in", "date": "2026-10-05",
     "snippet": "Submission deadline 23 Nov 2026 (extended; it was 26 Oct 2026). GEM/2026/B/8096659. Higher Education Department Delhi",
     "last_seen": "2026-11-05T08:00:00+00:00"}
  ],
  "ms": 2
}
```

Ranking: documents matching every word come first, then those matching any word, then (for a quoted phrase) the phrase alone. Within each group open tenders come before closed ones, then best text match (title counts most). Generic words such as "tender" do not decide a match. An empty list means our index holds nothing that matches; it does not mean the tender does not exist.

### 4.1 The index

SQLite full-text search (FTS5) in the Web API's own database. One document per tender, corrigendum or page. It stores the title, a short extract (600 characters at most), the reference, closing date and a link, never a copy of the page.

**Closing-date history.** When a tender is seen again with a different closing date, the change is kept. This is how the index reports an extension from our own observations.

It fills from three places:

| Source | How | Default |
|---|---|---|
| Official sources | The crawler: GeM's public bid listing (4 keywords an hour, rotating) and the CPPP, Central eTenders, Maharashtra and Tamil Nadu feeds (hourly; each feed lists its latest 10 tenders and 10 corrigenda) | On |
| BidReady | Every GeM bid and portal tender a user's search reads | On |
| Other sites | Sitemaps of host names in `WEBAPI_CRAWL_SITES`, daily, up to 100 pages a run | Off: add a site only after checking its terms of use |

A new index starts from `webapi/seed/index.jsonl` (official data only; rebuild with `python -m backend.tools.build_index_seed`). Tenders are dropped 90 days after closing.

### 4.2 The crawler

Names itself `BidReadyBot`; obeys robots.txt (longest match, wildcards, `Crawl-delay`, `Content-Signal: search=no`); treats an unreachable robots.txt as "no"; skips `noindex` pages; waits at least 2 s between requests to a host; stops at a bot challenge and never works around one. Run by hand with `python -m webapi.crawler [source ...]`.

```http
GET  /v1/index    {documents, tenders, open, closing_date_changes, last_seen, sites, crawls: [...]}
POST /v1/index    {"documents": [{url, title, text, ref, kind, key, closes, published}]}   -> {added, updated, moved, skipped}
```

`POST` takes 1-200 documents and needs a key listed in `WEBAPI_INDEX_KEYS`, because every caller searches the same index.

## 5. Fetch

```http
POST /v1/fetch
```

```json
{
  "urls": ["https://tntenders.gov.in/nggepnic_home_service/home/get-home-page-active-tenders"],
  "format": "markdown",
  "render": "auto",
  "wait_for": null,
  "include_links": false,
  "max_chars": 200000,
  "fresh": false,
  "method": "POST",
  "body": "1",
  "headers": {"Referer": "https://tntenders.gov.in/", "Content-Type": "application/x-www-form-urlencoded"}
}
```

| Field | Rules |
|---|---|
| `urls` | 1-10 public http(s) URLs (`url` is accepted for one). Fetched in parallel; one failing never fails the others. |
| `format` | `markdown` (default; headings, tables, lists and links kept), `text` (links and emphasis stripped), `html`. |
| `render` | `auto` (browser only when the static page is an empty script shell), `always`, `never`. |
| `wait_for` | CSS selector to wait for when rendering. |
| `method`, `body`, `headers` | For JSON endpoints that pages load their data from. `GET` or `POST`; body is a string up to 20 KB; only `Referer`, `Accept`, `Content-Type`, `Accept-Language`, `X-Requested-With` and `Origin` are forwarded. No cookies are kept between requests. |

`data`:

```json
{
  "results": [{
    "url": "...", "final_url": "...", "status": "success", "http_status": 200,
    "title": "", "text": "{\"latestTenders\": ...}", "data": {"latestTenders": {"latestTendersList": []}},
    "content_type": "application/json", "rendered": false, "truncated": false, "chars": 5161,
    "sha256": "…", "fetched_at": "2026-12-09T17:02:11Z", "ms": 512, "cached": false
  }],
  "errors": [{"url": "...", "code": "http_error", "error": "HTTP 404 from example.org"}]
}
```

`data` appears when the response is JSON. PDFs come back as text with a `## Page n` heading per page.

Fetch error codes: `blocked_url`, `timeout`, `network_error`, `http_error`, `too_large` (over `WEBAPI_FETCH_MAX_BYTES`, 15 MB), `too_many_redirects`, `unreadable_pdf`, `render_failed`, `render_timeout`, `render_unavailable`.

Speed: one pooled HTTP client (keep-alive, compression), at most `WEBAPI_FETCH_PER_HOST` (4) concurrent requests per host, a 10-minute cache with single-flight, and one shared Chromium for rendering, with images, fonts and media blocked.

**SSRF guard.** Every URL, every redirect hop, every request a rendered page makes, and every webhook URL must resolve only to public addresses. Loopback, private, link-local, multicast, reserved and cloud-metadata addresses are refused, and so are URLs with credentials, non-http schemes and `.local`/`.internal` hosts. Host verdicts are cached for 60 s. `WEBAPI_ALLOW_PRIVATE_NETWORKS=1` disables the guard for tests and trusted intranets only.

## 6. Monitors

```http
POST   /v1/monitors                  create + baseline run      201 (200 when it already existed)
GET    /v1/monitors                  list, each with last_run
GET    /v1/monitors/{id}             one monitor with last_run
PATCH  /v1/monitors/{id}             {status: active|paused, schedule_cron, webhook_url}
DELETE /v1/monitors/{id}             soft delete
POST   /v1/monitors/{id}/runs        run now
GET    /v1/monitors/{id}/runs?limit= run history, newest first (up to 60 kept)
```

Create:

```json
{
  "type": "search",
  "name": "BidReady · GEM/2026/B/8096659",
  "purpose": "Corrigendum, extension or cancellation of GeM bid GEM/2026/B/8096659",
  "schedule_cron": "30 0 * * *",
  "config": {"query": "\"GEM/2026/B/8096659\" corrigendum OR extension OR cancelled", "result_limit": 10},
  "webhook_url": "https://example.com/hooks/bid-watch"
}
```

| Type | `config` | A run reports |
|---|---|---|
| `search` | `query` (≤400 chars), `result_limit` (1-50) | `results`; `new_result_positions` (URLs no earlier run returned); `changed_positions` (same URL, title or snippet now different, which is how a moved deadline shows up) |
| `page` | `url`, `render`, `wait_for` | `snapshot` `{sha256, title, chars, diff: {added, removed, added_count, removed_count}}` when the text changed |

- **Schedule.** Five-field cron in UTC (`30 0 * * *` = 06:00 IST). Schedules more frequent than every 15 minutes are refused.
- **Baseline.** Create runs once immediately; the baseline never reports a change.
- **Idempotency.** Send `Idempotency-Key`. The same key returns the first monitor. Without a key, an active monitor with the same name, type and config is returned instead of a duplicate (`existing: true`).
- **Failures.** A failed run is stored with `status: failed` and `error`, and the monitor's `last_error` is set. The schedule continues.
- **Run statuses.** `success`, `failed`. `status_code` is 200 or 502 for compatibility with TinyFish-shaped clients.
- **Webhooks.** When a run detects a change, the API `POST`s `{"event": "monitor.change", "monitor": {...}, "run": {...}}` to `webhook_url`, retrying 3 times with backoff. With `WEBAPI_WEBHOOK_SECRET` set it adds `X-Webhook-Timestamp` and `X-Webhook-Signature: sha256=HMAC_SHA256(secret, timestamp + "." + body)`. Receivers should reject timestamps older than 5 minutes.

**Scheduler.** Due crawls run first. Due monitors are claimed atomically (no double runs), executed 4 at a time, and rescheduled for their next cron time. They are run by either:

- the background scheduler (`WEBAPI_SCHEDULER=on`, the default in the Docker image), every `WEBAPI_SCHEDULER_INTERVAL_S` (60) seconds; or
- an external cron calling `GET|POST /v1/cron/tick` with `Authorization: Bearer $WEBAPI_CRON_SECRET` (or a valid API key). BidReady exposes the same tick for in-process mode at `/api/cron/web-monitors` with `CRON_SECRET`.

## 7. Health and usage

```http
GET /healthz      {ok, version, search_providers: [...], browser, db, scheduler, auth}   (no key needed)
GET /v1/usage?days=30   {since, totals: {search, fetch, render, monitor_run}, days: [{day, kind, count}]}
```

Usage counts are per key per UTC day and are the basis for billing or quotas.

## 8. Storage

SQLite in WAL mode (`WEBAPI_DB`, default `webapi/data/webapi.sqlite3`; `/data/webapi.sqlite3` in Docker). Tables: `monitors`, `runs`, `usage`, `docs`, `docs_fts`, `doc_changes`, `crawls`. One API instance per database file. On Vercel the file is placed in `/tmp` and does not survive cold starts, so **production monitors and the growing search index need the API deployed as its own service with a volume** (on Vercel search answers from the starter set). To run several instances, move `webapi/store.py` to Postgres; every query goes through one helper.

## 9. Configuration

| Variable | Default | Purpose |
|---|---|---|
| `WEBAPI_KEYS` | (empty = open) | Accepted API keys, comma-separated |
| `WEBAPI_RATE_LIMIT_PER_MIN` | 120 | Requests a minute per key |
| `WEBAPI_INDEX_KEYS` | | Keys that may add documents to the index |
| `WEBAPI_CRAWL_SOURCES` | `gem,cppp,etenders,maha,tn` | Official sources to crawl |
| `WEBAPI_CRAWL_SITES` | | Other host names to index through their sitemaps |
| `WEBAPI_CRAWL_GEM_QUERIES` | IT hardware keywords | What the crawler looks up on GeM |
| `WEBAPI_CRAWL_PAGES_PER_RUN` / `WEBAPI_CRAWL_DELAY_S` | 100 / 2 | Crawl size and pace |
| `WEBAPI_BOT_USER_AGENT` | `BidReadyBot/1.0` | The crawler's name; add a contact page before launch |
| `WEBAPI_FETCH_TIMEOUT_S` | 20 | Per request |
| `WEBAPI_FETCH_MAX_BYTES` | 15000000 | Response size cap |
| `WEBAPI_FETCH_CACHE_SECONDS` | 600 | Fetch cache |
| `WEBAPI_FETCH_MAX_URLS` | 10 | URLs per fetch call |
| `WEBAPI_FETCH_PER_HOST` | 4 | Concurrent requests per host |
| `WEBAPI_BROWSER` | `auto` | `off` disables rendering |
| `WEBAPI_BROWSER_TIMEOUT_S` | 25 | Render timeout |
| `WEBAPI_DB` | `webapi/data/webapi.sqlite3` | Search index and monitor database |
| `WEBAPI_SCHEDULER` / `WEBAPI_SCHEDULER_INTERVAL_S` | `off` / 60 | Background scheduler |
| `WEBAPI_CRON_SECRET` | | Bearer secret for `/v1/cron/tick` |
| `WEBAPI_WEBHOOK_SECRET` | | HMAC key for webhooks |
| `WEBAPI_MAX_MONITORS_PER_KEY` | 500 | Active monitors per key |
| `WEBAPI_USER_AGENT` | Chrome-like UA + `BidReadyWeb/1.0` | Outgoing requests |

BidReady side: `WEBAPI_URL`, `WEBAPI_KEY`.

## 10. Deployment

| Setup | When | How |
|---|---|---|
| In-process | Development, a single long-running server | Leave `WEBAPI_URL` empty; call `/api/cron/web-monitors` from a scheduler, which also refreshes the index |
| Separate service (recommended for production) | BidReady on Vercel or several instances | `docker compose -f deploy/docker-compose.yml up -d --build` on a host in India (Mumbai). This brings up the API with Chromium and its crawler. Set `WEBAPI_URL` and `WEBAPI_KEY` in BidReady. |

Run the service in India: GeM refuses or drops connections from many non-Indian addresses, and the state portals are faster from Mumbai.

## 11. Performance compared with TinyFish

Measured 9 Dec 2026 from a non-Indian network, cold connections:

| Task | TinyFish (as recorded in the app) | Web API |
|---|---|---|
| Read a GePNIC portal's latest tenders | 3-7 s (CPPP 3.0 s); most titles missing; no corrigenda | 1.0-2.4 s through the portal's feed; full titles; latest corrigenda included |
| Repeat the same read within 10 min | a new billed call | under 1 ms from cache |
| GePNIC portal page after the Dec 2026 redesign | the home page no longer contains the tender table, so a page read finds nothing | feed first; rendered page as fallback (about 6-10 s with Chromium) |
| Update check (2 searches) | network calls, whole web | local index, a few ms, our sources only |
| Monitor results | only from create and run-now | every run stored and readable at any time |

TinyFish searched the whole web; our index covers only what it has crawled, so it starts narrower and grows every hour. Other tender sites' listings no longer appear unless a site is added to `WEBAPI_CRAWL_SITES`.

## 12. Tests

`python -m pytest webapi/tests -q`. No network is used. The HTTP transport is a fake, and the database is a temp file. The tests cover the HTML-to-markdown converter, cron, the SSRF guard (including a redirect to a private address), index search and ranking, hostile queries, closing-date history, the starter set, robots rules, the crawler, index write permission, fetch of HTML, JSON and redirects, monitor diffs, idempotency, ownership, the scheduler, the HTTP envelope, auth, rate limits, the cron secret, and the in-process client.

## 13. Roadmap

- Postgres store and a shared rate-limit store, for several API instances.
- `search_and_extract` task with a schema (bid number, closing date, corrigendum flag) for pages without a JSON feed.
- Corrigendum-feed monitor for CPPP and state tenders saved by reference number.
- More official sources: other state portals, and paging deeper than each portal's latest 10.
- Page-version archive for evidence snapshots.
