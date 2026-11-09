# BidReady

**Know if you qualify for a GeM bid before you spend time on it.**

BidReady is an eligibility pre-screen for real, open bids on GeM (Government e-Marketplace, India). It downloads the bid document, reads the four criteria that most often knock small suppliers out, checks every quote against the PDF, and compares the requirements with a supplier profile using fixed rules. Every answer points to the page it came from. TinyFish finds the bid across the wider web and flags corrigenda, extensions and changed deadlines that other tender sites report.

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
- **Web signals.** For every assessed bid, TinyFish Search finds where else it is listed and flags corrigendum, extension, cancellation and date-mismatch signals, each with the snippet it came from. GEM/2026/B/8096659 is listed on 7 sites, and tenderlelo shows 2 corrigenda with the deadline moved from 26 Oct to 23 Nov.
- **Rules.** GeM's own fields are encoded: the turnover threshold, years of experience, MSE and startup relaxation flags (Yes/No, Complete/Partial), OEM authorisation and EMD. The bid's own clause is applied as written: *"Under MSE category, only manufacturers for goods and Service Providers for Services are eligible for exemption from EMD. Traders are excluded."*

**What is sample data:** the four supplier profiles (for example Northstar IT Supplies, a Bengaluru IT reseller with Udyam MSE registration). Real company financials are not public, so the profiles are realistic but invented businesses.

## Pipeline

| # | Stage | Done by |
|---|---|---|
| 1 | Search: open bids by keyword | GeM BidPlus search; TinyFish Search for web discovery |
| 2 | Web check: where else the bid is listed, and corrigendum / extension / cancellation / date-mismatch signals | TinyFish Search |
| 3 | Fetch: download the bid PDF, keep a fingerprinted copy | BidReady code (TinyFish Fetch returns `proxy_error` on GeM pages, so the PDF is downloaded directly) |
| 4 | Extract: requirements and exact quotes | GeM template parser for labelled fields; Google AI tries the configured Gemma model, then Gemini, for terms-and-conditions clauses |
| 5 | Validate: every quote is on its page, numbers match, labels are on the page | BidReady code |
| 6 | Evaluate: four criteria vs the supplier profile | BidReady rules engine, version `2026.10-r4`, no AI |
| 7 | Report: verdict, page-cited reasons, web signals, documents to gather, open conditions | BidReady UI |

Google AI only extracts. A quote that fails validation leaves its criterion **Unresolved**; the rules engine never falls back to what the model claimed.

**Conditions, not decisions.** Some requirements are listed for a person to check instead of being decided automatically:
- the past-performance percentage, which some bids print in a non-text font;
- the OEM's own turnover.

## Where TinyFish is used

| Where | TinyFish product | What it does |
|---|---|---|
| Discovery (**New assessment → Web · TinyFish** tab) | Search | Finds tenders across the web, beyond GeM. Discovery metadata only, never eligibility evidence. |
| Web check (pipeline stage 2 of 7) | Search | For every assessed bid, finds where else it is listed and flags corrigendum, extension, cancellation and date-mismatch signals. Only results that name the exact bid number count. |
| Bid watch | Monitor | Watches saved bids daily for corrigenda, extensions and cancellations. |
| Other portals | Fetch | Reads CPPP (eprocure.gov.in) and Central eTenders live. CPPP was read in 3.0 s (7,083 characters). |

Real web-check results from the library:

| Bid | Result |
|---|---|
| GEM/2026/B/8096659 | Listed on 7 sites; tenderlelo shows 2 corrigenda and the deadline moved from 26 Oct to 23 Nov |
| GEM/2026/B/8000329 | tender247 shows a deadline of 15-09-2026, while GeM says 27 Feb 2027 (date mismatch) |
| GEM/2026/B/8167057 | Listed on 6 sites, no signals |

**Limits.** TinyFish Fetch returns `proxy_error` on GeM pages, so our code downloads GeM PDFs directly. Web signals are for a person to check against GeM, not verdicts: they never change an eligibility result.

## Verdicts

| Verdict | Meaning |
|---|---|
| Eligible | Every requirement the bid sets is met |
| Eligible with relaxation | The bid grants an MSE or startup relaxation, the supplier's status and role qualify, and the proof is on file |
| Not eligible | A requirement fails and no relaxation in the bid covers it |
| Needs manual review | A quote could not be verified, or a condition needs a person to read the PDF |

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
| `TINYFISH_API_KEY` | Optional | TinyFish web discovery and checks, Bid watch, and live reads from other tender portals. GeM search and assessments work without it. |

These are configuration overrides, not credentials; defaults are already provided in `.env.example`:

| Variable | Default | Purpose |
|---|---|---|
| `BIDREADY_MODE` | `live` | Uses the real GeM bid library and live GeM search. |
| `GEMMA_MODEL` | `gemma-4-26b-a4b-it` | Tried first for extraction and text chat. |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | Fallback when the primary model request fails. |
| `TINYFISH_SEARCH_URL` | `https://api.search.tinyfish.ai/` | TinyFish Search endpoint override. |
| `TINYFISH_FETCH_URL` | `https://api.fetch.tinyfish.ai` | TinyFish Fetch endpoint override. |
| `TINYFISH_MONITORS_URL` | `https://agent.tinyfish.ai` | TinyFish Monitors endpoint override. |

Both model IDs are available in the Google AI Studio model catalog and use `GOOGLE_API_KEY`. If a request returns HTTP 429, check AI Studio quota and billing or configure a model with available quota. TinyFish URL variables can normally be left unchanged. Never commit real API keys; `.env` is gitignored.

Tests: `python -m pytest backend/tests -q` (install `pytest` separately if it is not already available).

Refresh the bid library (downloads open bids; Google AI reads any bid not yet cached, which may incur Google AI usage):

```bash
python -m backend.tools.build_corpus
python -m backend.tools.build_corpus --rebuild-library
```

## Layout

```
backend/   FastAPI app, GeM search and download, PDF parser, Google AI extraction, validator, rules engine,
           TinyFish web check (signals.py), Bid watch (monitor.py), Other portals (portals.py), tests
backend/corpus/  stored bid PDFs, library index, cached AI reads, saved web checks (signals/), portal reads (portals/)
frontend/  index.html (landing), app.html (app shell), assets/ (shared), pages/ (one module per screen)
docs/      build plan, API contract, demo script
```

## Scope

BidReady is a pre-screen of four eligibility criteria. It does not check technical specifications, past-performance quantities, delivery or warranty, does not prepare or submit bids, and does not guarantee acceptance or award. The bid document on GeM remains the source of truth.
