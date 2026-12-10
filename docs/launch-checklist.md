# BidReady: Public Launch Checklist

Status on 10 Dec 2026. "Done" means built and covered by tests; "To do" items are open.

## Blockers (do not open sign-up before these)

| # | Item | Status | Notes |
|---|---|---|---|
| 1 | **Accounts and per-organisation data isolation** | To do | No login today: every visitor shares the same supplier profiles, assessments and watches. The model is specified in `docs/msme-customer-api-context.md`. |
| 2 | **Durable storage** for profiles, assessments, uploaded documents and watches | To do | Today these live in memory and local files (`backend/store.json`, `backend/uploads/`, `backend/corpus/watches.json`). On Vercel they are lost on every cold start. Needs a database and object storage. |
| 3 | **Our own search engine** | Done | No outside search provider. The crawler and index are in `webapi/`; coverage grows as it runs. |
| 4 | **Web API as its own service in India** | To do (ops) | Needed for a search index that keeps growing, durable Bid watch monitors and browser rendering; none of these work on Vercel. Deploy `deploy/docker-compose.yml`, then set `WEBAPI_URL` and `WEBAPI_KEY` in BidReady. |
| 5 | **Stop the old TinyFish monitor** `e730cef3-2cbc-4f4e-a488-b3b584d75c79` | To do (owner) | It is billed daily until deleted at TinyFish. First run `python -m backend.tools.migrate_watches --apply` against the production Web API to recreate the watch there. |
| 6 | **Privacy policy, terms of use, data deletion** | To do | Supplier financials, GSTIN and Udyam numbers are personal or business-sensitive data. |
| 7 | **Terms of use of every source we read** | To do | Confirm that reading the GePNIC feeds and GeM search hourly is acceptable. Only official sources are crawled by default; check a site's terms before adding it to `WEBAPI_CRAWL_SITES`. |
| 8 | **Make the GitHub repository private** | To do (owner) | The code is marked proprietary (`LICENSE`) but the repository can be read without a login. Put the legal owner's name in `LICENSE`. |

## Built in this release

| Area | What | Where |
|---|---|---|
| Own Web API | Proprietary search (our crawler, index and closing-date history), fetch (markdown, PDF, JSON, browser fallback), monitors (cron, diffs, webhooks), API keys, rate limits, usage, SSRF guard | `webapi/`, `docs/web-api-spec.md` |
| Portals | JSON feed per GePNIC portal: about 1 s, full titles, corrigenda; page fallback | `backend/portals.py` |
| Bid watch | Daily index search plus GeM's own closing date; scheduled runs visible without re-running | `backend/monitor.py` |
| Hardening | CORS allow-list, security headers, HSTS in production, `/docs` hidden in production, reviewer token, per-IP limits on costly actions, upstream errors no longer surface as 500s | `backend/main.py`, `backend/monitor.py`, `backend/sources.py` |
| Tests | 173 passing | `backend/tests/`, `webapi/tests/` |

## Production configuration

BidReady (Vercel → Settings → Environment Variables):

| Variable | Value |
|---|---|
| `BIDREADY_ENV` | `production` |
| `BIDREADY_MODE` | `live` (the handoff noted the live site still reported `synthetic`) |
| `GOOGLE_API_KEY` | AI Studio key with billing and quota for expected volume |
| `WEBAPI_URL`, `WEBAPI_KEY` | The Web API deployment and one of its `WEBAPI_KEYS` |
| `ADMIN_TOKEN` | Long random string; reviewers send it as `X-Admin-Token` |
| `ALLOWED_ORIGINS` | Only needed if another site calls the API from a browser |
| `NEW_READS_PER_HOUR` | 30 (lower it if AI spend needs a tighter cap) |

Web API (`deploy/webapi.env`): `WEBAPI_KEYS`, `WEBAPI_INDEX_KEYS` (BidReady's key), `WEBAPI_BOT_USER_AGENT` with a contact page, `WEBAPI_WEBHOOK_SECRET`.

Remove the old `TINYFISH_*` variables once the migration is done; nothing reads them any more.

## Before announcing

- [ ] From the production host, confirm `GET /v1/index` shows every crawl source without an error, above all `gem` (not testable from outside India), and portal reads under 1.5 s.
- [ ] Run one assessment end to end and one Bid watch check on production; confirm `/api/integrations` shows the Web API `ok`, a growing index and `browser: true`.
- [ ] Confirm GeM answers from the production region (GeM drops connections from many non-Indian addresses).
- [ ] Set up uptime checks on `/api/health` and the Web API `/healthz`, plus error alerts.
- [ ] Back up the Web API volume (`/data/webapi.sqlite3`) daily.
- [ ] Resolve the name clash noted in the handoff (another "BIDREADY" at bidready.vercel.app) before marketing.
