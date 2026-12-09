# BidReady: Public Launch Checklist

Status on 9 Dec 2026. "Done" means built and covered by tests; "To do" items are open.

## Blockers (do not open sign-up before these)

| # | Item | Status | Notes |
|---|---|---|---|
| 1 | **Accounts and per-organisation data isolation** | To do | No login today: every visitor shares the same supplier profiles, assessments and watches. The model is specified in `docs/msme-customer-api-context.md`. |
| 2 | **Durable storage** for profiles, assessments, uploaded documents and watches | To do | Today these live in memory and local files (`backend/store.json`, `backend/uploads/`, `backend/corpus/watches.json`). On Vercel they are lost on every cold start. Needs a database and object storage. |
| 3 | **A search provider** for the Web API | To do (ops) | Deploy `deploy/docker-compose.yml` (includes SearXNG) or set `BRAVE_API_KEY` / `SERPER_API_KEY`. Without one, the web check, web search tab and matching from tender sites report "no search provider is configured"; GeM search, portals and assessments still work. |
| 4 | **Web API as its own service in India** | To do (ops) | Needed for durable Bid watch monitors and for browser rendering, neither of which works on Vercel. Set `WEBAPI_URL` and `WEBAPI_KEY` in BidReady. |
| 5 | **Stop the old TinyFish monitor** `e730cef3-2cbc-4f4e-a488-b3b584d75c79` | To do (owner) | It is billed daily until deleted at TinyFish. First run `python -m backend.tools.migrate_watches --apply` against the production Web API to recreate the watch there. |
| 6 | **Privacy policy, terms of use, data deletion** | To do | Supplier financials, GSTIN and Udyam numbers are personal or business-sensitive data. |
| 7 | **Portal terms of use** | To do | Confirm that reading the GePNIC home-page feed and GeM search at production volume is acceptable; keep request rates low (6 h portal cache, per-host concurrency 4). |

## Built in this release

| Area | What | Where |
|---|---|---|
| Own Web API | Search (parallel providers, merge, deadline, cache), fetch (markdown, PDF, JSON, browser fallback), monitors (cron, diffs, webhooks), API keys, rate limits, usage, SSRF guard | `webapi/`, `docs/web-api-spec.md` |
| Portals | JSON feed per GePNIC portal: about 1 s, full titles, corrigenda; page fallback | `backend/portals.py` |
| Bid watch | Daily web search plus GeM's own closing date; scheduled runs visible without re-running | `backend/monitor.py` |
| Hardening | CORS allow-list, security headers, HSTS in production, `/docs` hidden in production, reviewer token, per-IP limits on costly actions, upstream errors no longer surface as 500s | `backend/main.py`, `backend/monitor.py`, `backend/sources.py` |
| Tests | 156 passing: 124 BidReady, 32 Web API | `backend/tests/`, `webapi/tests/` |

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

Web API (`deploy/webapi.env`): `WEBAPI_KEYS`, optional `BRAVE_API_KEY` / `SERPER_API_KEY`, `WEBAPI_WEBHOOK_SECRET`, and a real `secret_key` in `deploy/searxng/settings.yml`.

Remove the old `TINYFISH_*` variables once the migration is done; nothing reads them any more.

## Before announcing

- [ ] From the production host, measure web check p50/p95 (target under 2 s / 5 s) and portal reads (target under 1.5 s).
- [ ] Run one assessment end to end and one Bid watch check on production; confirm `/api/integrations` shows the Web API `ok`, at least one search provider and `browser: true`.
- [ ] Confirm GeM answers from the production region (GeM drops connections from many non-Indian addresses).
- [ ] Set up uptime checks on `/api/health` and the Web API `/healthz`, plus error alerts.
- [ ] Back up the Web API volume (`/data/webapi.sqlite3`) daily.
- [ ] Resolve the name clash noted in the handoff (another "BIDREADY" at bidready.vercel.app) before marketing.
