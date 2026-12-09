# BidReady Web API: Specification

Version 1.0 · 9 Dec 2026 · code in `webapi/` · replaces TinyFish Search, Fetch and Monitors

## 1. Purpose and boundary

The Web API gives BidReady (and any other client) three things: **search** the web, **fetch** pages, PDFs and JSON endpoints as clean text, and **monitor** a search or a page for changes. It owns no tender logic.

```text
Web API:    search, fetch, render, extract text, monitor, detect changes
BidReady:   tender normalisation, PDF evidence validation, supplier matching,
            deterministic rules, eligibility verdicts, audit trail, UI
```

Rules that stay with BidReady:

- Web results are discovery evidence only and never change an eligibility verdict.
- External results count only when they name the exact bid number; BidReady checks this itself.
- The official GeM PDF is the source of truth. GeM PDFs and GeM search are read by BidReady's own code (`backend/sources.py`), not through the Web API.

## 2. Where BidReady uses it

| BidReady feature | Web API call | Module |
|---|---|---|
| Web check on every assessment (other listings, corrigendum, extension, cancellation, date mismatch) | 2 searches in parallel | `backend/signals.py` |
| Matching tenders for a supplier (bid numbers found on tender sites, then confirmed on GeM) | up to 4 searches | `backend/matching.py` |
| Web search tab (discovery beyond GeM) | 1 search | `backend/main.py` `/api/live-search` |
| Other portals (CPPP, Central eTenders, Maharashtra, Tamil Nadu) | 1 fetch of the portal's JSON feed (POST); rendered page as fallback | `backend/portals.py` |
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
  "usage": {"provider": "searxng+brave", "cached": false, "duration_ms": 840}
}
```

| `status` | Meaning |
|---|---|
| `success` | Everything asked for was done. |
| `partial` | Some providers or URLs failed; `data` holds what succeeded and `warnings`/`errors` say what did not. |
| `failed` | Nothing usable; `errors[0].code` says why. |

`X-Request-Id` is echoed (or generated) on every response.

**Error codes.**

| HTTP | `code` | When |
|---|---|---|
| 400 | `bad_request` | Invalid input (empty query, bad cron, private URL, too many URLs) |
| 401 | `unauthorized` | Missing or wrong API key |
| 404 | `not_found` | Unknown monitor, or one owned by another key |
| 422 | `bad_request` | Body failed schema validation |
| 429 | `rate_limited` | More than `WEBAPI_RATE_LIMIT_PER_MIN` requests a minute for this key (fetch counts one per URL; monitor create and run count two) |
| 429 | `limit_reached` | More than `WEBAPI_MAX_MONITORS_PER_KEY` active monitors |
| 502 | `upstream_failed` | Every search provider failed, or every URL of a fetch failed |
| 503 | `no_provider` | No search provider is configured |
| 500 | `internal_error` | Unexpected; details are logged, not returned |

## 4. Search

```http
GET  /v1/search?query=<q>&limit=10&providers=searxng,brave&fresh=0
POST /v1/search   {"query": "...", "limit": 10, "providers": ["searxng"], "fresh": false}
```

| Field | Rules |
|---|---|
| `query` | 1-400 characters. Quotes and `OR` are passed to providers unchanged. |
| `limit` | 1-50, default 10. |
| `providers` | Optional subset of the configured providers. |
| `fresh` | Skip the cache. |

`data`:

```json
{
  "query": "\"GEM/2026/B/8096659\"",
  "results": [
    {"position": 1, "title": "Core Switch ... GEM/2026/B/8096659", "url": "https://www.tender247.com/...",
     "snippet": "... 2 corrigenda · last on 23 Oct 2026 ...", "site_name": "tender247.com",
     "date": "2026-10-23", "providers": ["searxng", "brave"]}
  ],
  "providers": {"searxng": {"count": 9, "ms": 610, "cached": false}, "brave": {"count": 10, "ms": 380, "cached": false}},
  "ms": 612
}
```

Behaviour:

1. Every enabled provider runs in parallel: `searxng` (`SEARXNG_URL`, self-hosted, no per-query fee), `brave` (`BRAVE_API_KEY`), `serper` (`SERPER_API_KEY`, Google results, `gl=in`).
2. The response returns when all have answered or `WEBAPI_SEARCH_DEADLINE_MS` (4000) passes. A provider that misses the deadline is reported as `timeout`; its answer still lands in the per-provider cache for the next call.
3. Results are interleaved by rank, de-duplicated by canonical URL (scheme, `www.`, trailing slash, fragment and tracking parameters ignored), the longest snippet is kept, and a URL returned by several providers moves up.
4. Complete answers are cached for `WEBAPI_SEARCH_CACHE_SECONDS` (900). Partial answers are not cached. Identical concurrent queries share one upstream call (single-flight).
5. One provider failing gives `partial`; all failing gives `502 upstream_failed`. An empty `results` list with `success` means the web really has nothing.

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
| `search` | `query` (≤400 chars), `result_limit` (1-50) | `results`; `new_result_positions` (URLs no earlier run returned); `changed_positions` (same URL, title or snippet now different, which is how an aggregator's edited deadline usually shows up) |
| `page` | `url`, `render`, `wait_for` | `snapshot` `{sha256, title, chars, diff: {added, removed, added_count, removed_count}}` when the text changed |

- **Schedule.** Five-field cron in UTC (`30 0 * * *` = 06:00 IST). Schedules more frequent than every 15 minutes are refused.
- **Baseline.** Create runs once immediately; the baseline never reports a change.
- **Idempotency.** Send `Idempotency-Key`. The same key returns the first monitor. Without a key, an active monitor with the same name, type and config is returned instead of a duplicate (`existing: true`).
- **Failures.** A failed run is stored with `status: failed` and `error`, and the monitor's `last_error` is set. The schedule continues.
- **Run statuses.** `success`, `partial` (some search providers failed), `failed`. `status_code` is 200 or 502 for compatibility with TinyFish-shaped clients.
- **Webhooks.** When a run detects a change, the API `POST`s `{"event": "monitor.change", "monitor": {...}, "run": {...}}` to `webhook_url`, retrying 3 times with backoff. With `WEBAPI_WEBHOOK_SECRET` set it adds `X-Webhook-Timestamp` and `X-Webhook-Signature: sha256=HMAC_SHA256(secret, timestamp + "." + body)`. Receivers should reject timestamps older than 5 minutes.

**Scheduler.** Due monitors are claimed atomically (no double runs), executed 4 at a time, and rescheduled for their next cron time. They are run by either:

- the background scheduler (`WEBAPI_SCHEDULER=on`, the default in the Docker image), every `WEBAPI_SCHEDULER_INTERVAL_S` (60) seconds; or
- an external cron calling `GET|POST /v1/cron/tick` with `Authorization: Bearer $WEBAPI_CRON_SECRET` (or a valid API key). BidReady exposes the same tick for in-process mode at `/api/cron/web-monitors` with `CRON_SECRET`.

## 7. Health and usage

```http
GET /healthz      {ok, version, search_providers: [...], browser, db, scheduler, auth}   (no key needed)
GET /v1/usage?days=30   {since, totals: {search, fetch, render, monitor_run}, days: [{day, kind, count}]}
```

Usage counts are per key per UTC day and are the basis for billing or quotas.

## 8. Storage

SQLite in WAL mode (`WEBAPI_DB`, default `webapi/data/webapi.sqlite3`; `/data/webapi.sqlite3` in Docker). Tables: `monitors`, `runs`, `usage`. One API instance per database file. On Vercel the file is placed in `/tmp` and does not survive cold starts, so **production monitors need the API deployed as its own service with a volume**. To run several instances, move `webapi/store.py` to Postgres; every query goes through one helper.

## 9. Configuration

| Variable | Default | Purpose |
|---|---|---|
| `WEBAPI_KEYS` | (empty = open) | Accepted API keys, comma-separated |
| `WEBAPI_RATE_LIMIT_PER_MIN` | 120 | Requests a minute per key |
| `SEARXNG_URL` / `BRAVE_API_KEY` / `SERPER_API_KEY` | | Search providers; each one present is enabled |
| `WEBAPI_SEARCH_PROVIDERS` | `searxng,brave,serper` | Order and subset |
| `WEBAPI_SEARCH_DEADLINE_MS` | 4000 | Answer deadline |
| `WEBAPI_SEARCH_CACHE_SECONDS` | 900 | Search cache |
| `WEBAPI_SEARCH_REGION` | `in` | Country for providers that take one |
| `WEBAPI_FETCH_TIMEOUT_S` | 20 | Per request |
| `WEBAPI_FETCH_MAX_BYTES` | 15000000 | Response size cap |
| `WEBAPI_FETCH_CACHE_SECONDS` | 600 | Fetch cache |
| `WEBAPI_FETCH_MAX_URLS` | 10 | URLs per fetch call |
| `WEBAPI_FETCH_PER_HOST` | 4 | Concurrent requests per host |
| `WEBAPI_BROWSER` | `auto` | `off` disables rendering |
| `WEBAPI_BROWSER_TIMEOUT_S` | 25 | Render timeout |
| `WEBAPI_DB` | `webapi/data/webapi.sqlite3` | Monitor database |
| `WEBAPI_SCHEDULER` / `WEBAPI_SCHEDULER_INTERVAL_S` | `off` / 60 | Background scheduler |
| `WEBAPI_CRON_SECRET` | | Bearer secret for `/v1/cron/tick` |
| `WEBAPI_WEBHOOK_SECRET` | | HMAC key for webhooks |
| `WEBAPI_MAX_MONITORS_PER_KEY` | 500 | Active monitors per key |
| `WEBAPI_USER_AGENT` | Chrome-like UA + `BidReadyWeb/1.0` | Outgoing requests |

BidReady side: `WEBAPI_URL`, `WEBAPI_KEY`.

## 10. Deployment

| Setup | When | How |
|---|---|---|
| In-process | Development, a single long-running server | Leave `WEBAPI_URL` empty; set a search provider in BidReady's `.env`; run `/api/cron/web-monitors` from a scheduler, or set `WEBAPI_SCHEDULER=on` |
| Separate service (recommended for production) | BidReady on Vercel or several instances | `docker compose -f deploy/docker-compose.yml up -d --build` on a host in India (Mumbai). This brings up the API with Chromium plus a private SearXNG. Set `WEBAPI_URL` and `WEBAPI_KEY` in BidReady. |

Run the service in India: GeM refuses or drops connections from many non-Indian addresses, and the state portals are faster from Mumbai.

## 11. Performance compared with TinyFish

Measured 9 Dec 2026 from a non-Indian network, cold connections:

| Task | TinyFish (as recorded in the app) | Web API |
|---|---|---|
| Read a GePNIC portal's latest tenders | 3-7 s (CPPP 3.0 s); most titles missing; no corrigenda | 1.0-2.4 s through the portal's feed; full titles; latest corrigenda included |
| Repeat the same read within 10 min | a new billed call | under 1 ms from cache |
| GePNIC portal page after the Dec 2026 redesign | the home page no longer contains the tender table, so a page read finds nothing | feed first; rendered page as fallback (about 6-10 s with Chromium) |
| Web check (2 searches) | sequential | parallel, deadline-bound, cached for 15 min |
| Monitor results | only from create and run-now | every run stored and readable at any time |

Live search latency depends on the providers configured. It was not measured here because no provider was configured on the test machine. Measure p50 and p95 from the production host before launch.

## 12. Tests

`python -m pytest webapi/tests -q`. No network is used. Providers and the HTTP transport are fakes, and the database is a temp file. The tests cover the HTML-to-markdown converter, cron, the SSRF guard (including a redirect to a private address), merge and de-duplication, deadline and partial answers, caching and single-flight, the provider adapters' response mapping, fetch of HTML, JSON and redirects, monitor diffs, idempotency, ownership, the scheduler, the HTTP envelope, auth, rate limits, the cron secret, and the in-process client.

## 13. Roadmap

- Postgres store and a shared rate-limit store, for several API instances.
- `search_and_extract` task with a schema (bid number, closing date, corrigendum flag) for pages without a JSON feed.
- Corrigendum-feed monitor for CPPP and state tenders saved by reference number.
- Per-source policies (crawl delay, terms-of-use status) and source trust scores.
- Page-version archive for evidence snapshots.
