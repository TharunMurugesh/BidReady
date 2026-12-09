# BidReady

**Know if you qualify for a GeM bid before you spend time on it.**

BidReady is an eligibility pre-screen for real, open bids on GeM (Government e-Marketplace, India). It downloads the bid document, reads the four criteria that most often knock small suppliers out, checks every quote against the PDF, and compares the requirements with a supplier profile using fixed rules. Every answer points to the page it came from. BidReady's own Web API finds the bid across the wider web, flags corrigenda, extensions and changed deadlines that other tender sites report, and watches saved bids against GeM's own closing date.

| Criterion | What is checked |
|---|---|
| Turnover | Minimum average annual turnover (lakh, last 3 financial years) vs the supplier's figures |
| Prior experience | Years of past experience: financial years with supplies of a similar category to Central/State Govt or PSU |
| OEM authorisation | Required when the bid lists it under "Document required from seller"; manufacturers authorise themselves |
| EMD / exemption | EMD amount, and whether the MSE or startup exemption really applies to this supplier |

A criterion the bid does not set is marked **Not required**, not guessed.

## What is real

- **Bids.** The library holds 23 open GeM bids downloaded from `bidplus.gem.gov.in/showbidDocument/<id>`: laptops, desktops, all-in-one PCs, MFPs, network switches and CCTV, closing between 19 Nov 2026 and 27 Feb 2027.
- **Live GeM.** The app searches GeM BidPlus for open bids right now. On 29 Oct 2026 that was 551 laptop bids and 783 desktop bids. **Read & assess** downloads any of them, reads it and runs the rules in about 20 seconds.
- **Evidence.** The stored bid library includes 380 extracted clauses; every quote was found word for word on its cited page. New reads use the configured Google AI model and are cached, so re-assessing is free. Google usage charges depend on the selected model and account.
- **Web signals.** For every assessed bid, the Web API's search finds where else it is listed and flags corrigendum, extension, cancellation and date-mismatch signals, each with the snippet it came from. GEM/2026/B/8096659 is listed on 7 sites, and tenderlelo shows 2 corrigenda with the deadline moved from 26 Oct to 23 Nov.
- **Rules.** GeM's own fields are encoded: the turnover threshold, years of experience, MSE and startup relaxation flags (Yes/No, Complete/Partial), OEM authorisation and EMD. The bid's own clause is applied as written: *"Under MSE category, only manufacturers for goods and Service Providers for Services are eligible for exemption from EMD. Traders are excluded."*

**What is sample data:** the four supplier profiles (for example Northstar IT Supplies, a Bengaluru IT reseller with Udyam MSE registration). Real company financials are not public, so the profiles are realistic but invented businesses.

## Pipeline

| # | Stage | Done by |
|---|---|---|
| 1 | Search: open bids by keyword | GeM BidPlus search; Web API search for web discovery |
| 2 | Web check: where else the bid is listed, and corrigendum / extension / cancellation / date-mismatch signals | Web API search (2 queries in parallel) |
| 3 | Fetch: download the bid PDF, keep a fingerprinted copy | BidReady code, directly from GeM |
| 4 | Extract: requirements and exact quotes | GeM template parser for labelled fields; Google AI tries the configured Gemma model, then Gemini, for terms-and-conditions clauses |
| 5 | Validate: every quote is on its page, numbers match, labels are on the page | BidReady code |
| 6 | Evaluate: four criteria vs the supplier profile | BidReady rules engine, version `2026.10-r4`, no AI |
| 7 | Report: verdict, page-cited reasons, web signals, documents to gather, open conditions | BidReady UI |

Google AI only extracts. A quote that fails validation leaves its criterion **Unresolved**; the rules engine never falls back to what the model claimed.

**Conditions, not decisions.** Some requirements are listed for a person to check instead of being decided automatically:
- the past-performance percentage, which some bids print in a non-text font;
- the OEM's own turnover.

## BidReady Web API

Web search, page fetching and monitoring run on BidReady's own service in `webapi/`, which replaced TinyFish in Dec 2026. Full contract: [docs/web-api-spec.md](docs/web-api-spec.md).

| Where | Web API feature | What it does |
|---|---|---|
| Discovery (**New assessment → Web search** tab) | Search | Finds tenders across the web, beyond GeM. Discovery metadata only, never eligibility evidence. |
| Web check (pipeline stage 2 of 7) | Search | For every assessed bid, finds where else it is listed and flags corrigendum, extension, cancellation and date-mismatch signals. Only results that name the exact bid number count. |
| Matching tenders | Search | Finds GeM bid numbers on tender sites; each is confirmed on GeM before it is shown. |
| Bid watch | Monitors | Searches the web daily for each saved bid, and each check also asks GeM whether the closing date moved. |
| Other portals | Fetch | Reads CPPP, Central eTenders, Maharashtra and Tamil Nadu from each portal's own tender feed in about 1 s, with full titles and the latest corrigenda. |

How it is faster and more reliable than the previous provider:
- Search queries every configured engine in parallel (self-hosted SearXNG, Brave, Serper), merges and de-duplicates the results, and answers within a 4 s deadline. One engine failing gives a partial answer, not an outage.
- Repeat searches and page reads come from a cache in under a millisecond; identical concurrent requests share one upstream call.
- Government portals are read from the JSON feed their own pages load. TinyFish read the page instead: 3-7 s, most titles lost, no corrigenda. After the portals' late-2026 redesign, that page has no tender table at all.
- Script-driven pages fall back to a headless browser only when needed. Every fetch is checked against private and internal addresses (SSRF guard).

It runs in-process by default (no network hop). For production, deploy it as its own service in India with `deploy/docker-compose.yml`, then set `WEBAPI_URL` and `WEBAPI_KEY`.

Saved web-check results in the library (recorded Oct 2026):

| Bid | Result |
|---|---|
| GEM/2026/B/8096659 | Listed on 7 sites; tenderlelo shows 2 corrigenda and the deadline moved from 26 Oct to 23 Nov |
| GEM/2026/B/8000329 | tender247 shows a deadline of 15-09-2026, while GeM says 27 Feb 2027 (date mismatch) |
| GEM/2026/B/8167057 | Listed on 6 sites, no signals |

**Limits.** Web search needs at least one search provider configured (see below). Web signals are for a person to check against GeM, not verdicts: they never change an eligibility result.

## Verdicts

| Verdict | Meaning |
|---|---|
| Eligible | Every requirement the bid sets is met |
| Eligible with relaxation | The bid grants an MSE or startup relaxation, the supplier's status and role qualify, and the proof is on file |
| Not eligible | A requirement fails and no relaxation in the bid covers it |
| Needs manual review | A quote could not be verified, or a condition needs a person to read the PDF |

## Before going live

See [docs/launch-checklist.md](docs/launch-checklist.md). The two blockers are accounts with per-organisation data isolation and durable storage; today every visitor shares the same profiles and data.

## Run it

Requires Python 3.11+.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
python -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 (landing page) or http://127.0.0.1:8000/app.html (app). Stop the server with Ctrl+C; leave the virtual environment with `deactivate`.

### Environment keys

No API keys are required to start the app or use the stored bid library and supplier profiles. Set keys in `.env` (do not overwrite an existing `.env`) to enable integrations:

| Variable | Required? | Enables |
|---|---|---|
| `GOOGLE_API_KEY` | Optional to start; needed for live AI | Google AI Studio key for uncached/new bid reads and the text assistant. Without it, cached reads and the GeM template parser still work. |
| `SEARXNG_URL`, `BRAVE_API_KEY` or `SERPER_API_KEY` | Optional | At least one enables web search: the web check, the Web search tab and matching from tender sites. GeM search, portals and assessments work without one. |
| `WEBAPI_URL`, `WEBAPI_KEY` | Production | A separately deployed Web API. Leave empty to run it in-process. |

These are configuration overrides, not credentials; defaults are already provided in `.env.example`:

| Variable | Default | Purpose |
|---|---|---|
| `BIDREADY_MODE` | `live` | Uses the real GeM bid library and live GeM search. |
| `GEMMA_MODEL` | `gemma-4-26b-a4b-it` | Tried first for extraction and text chat. |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | Fallback when the primary model request fails. |
| `BIDREADY_ENV` | (empty) | `production` turns on HSTS, hides `/docs` and requires `ADMIN_TOKEN` for reviewer actions. |
| `ALLOWED_ORIGINS` | `*` outside production, none in production | Origins allowed to call the API from a browser. |
| `ADMIN_TOKEN` | (empty) | Reviewer token for MSME verification decisions (`X-Admin-Token`). |
| `CRON_SECRET` | (empty) | Bearer secret for `/api/cron/web-monitors` (runs due watches when the Web API is in-process). |
| `NEW_READS_PER_HOUR` | 30 | New (uncached) bid reads per visitor IP per hour. |

Both model IDs are available in the Google AI Studio model catalog and use `GOOGLE_API_KEY`. If a request returns HTTP 429, check AI Studio quota and billing or configure a model with available quota. Web API service settings are listed in [docs/web-api-spec.md](docs/web-api-spec.md). Never commit real API keys; `.env` is gitignored.

Tests: `python -m pytest backend/tests webapi/tests -q` (install `pytest` separately if it is not already available).

Run the Web API on its own: `python -m uvicorn webapi.app:app --port 8100` (docs at http://127.0.0.1:8100/docs). With Docker, including a private SearXNG: `docker compose -f deploy/docker-compose.yml up -d --build`.

Move Bid watches made with TinyFish to the Web API: `python -m backend.tools.migrate_watches` (dry run), then `--apply`. Delete the old monitors at TinyFish afterwards; they are billed until you do.

Refresh the bid library (downloads open bids; Google AI reads any bid not yet cached, which may incur Google AI usage):

```bash
python -m backend.tools.build_corpus
python -m backend.tools.build_corpus --rebuild-library
```

## Layout

```
backend/   FastAPI app, GeM search and download, PDF parser, Google AI extraction, validator, rules engine,
           web check (signals.py), Bid watch (monitor.py), Other portals (portals.py), tests
webapi/    BidReady Web API: search (search.py), fetch (fetch.py, htmlmd.py), monitors (monitors.py, cron.py,
           store.py), HTTP app (app.py), client used by BidReady (client.py), SSRF guard (netguard.py), tests
deploy/    docker-compose for the Web API with a private SearXNG
backend/corpus/  stored bid PDFs, library index, cached AI reads, saved web checks (signals/), portal reads (portals/)
frontend/  index.html (landing), app.html (app shell), assets/ (shared), pages/ (one module per screen)
docs/      Web API spec, launch checklist, customer API context, handoff, demo script, original build plan
```

## Scope

BidReady is a pre-screen of four eligibility criteria. It does not check technical specifications, past-performance quantities, delivery or warranty, does not prepare or submit bids, and does not guarantee acceptance or award. The bid document on GeM remains the source of truth.
