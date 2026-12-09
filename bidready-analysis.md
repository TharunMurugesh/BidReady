# BidReady: Requirements, Customers, Competitors, Differentiation

*Analysis date: 27 Oct 2026; updated 9 Dec 2026 for public launch and the move from TinyFish to BidReady's own Web API (FR-11, FR-12, Sections 3.6 and 4.9). Basis: the BidReady deck/description plus web research on the Indian tender-tech and web-data markets. Competitor details come from vendor marketing pages, directory listings and press coverage. I did not test any competitor product, so treat "what they have" as claimed, not verified.*

---

## 0. Summary

- **What it is:** a pre-screen that checks a supplier profile against four tender criteria (turnover, prior experience, OEM authorization, EMD/relaxation) and returns a verdict with clause-level evidence.
- **Market reality:** "AI reads the tender and checks eligibility against your profile" is already shipped by several Indian products (Section 3). It is a crowded feature, not an open gap.
- **Where BidReady can still be different:** evidence rigor (programmatic quote validation, a tri-state rules engine), correct handling of relaxations (trader vs manufacturer, tender-specific denial of exemptions), GeM-template-aware parsing, and actionable gap-closing. Details in Section 4.
- **Biggest risks:** weak pricing power, dependency on retrieval from GeM/portals, and an evaluation plan (3 PDFs) too small to support any accuracy claim. Details in Section 5.
- **Dec 2026 change:** web search, page fetch and bid monitoring now run on BidReady's own Web API (`webapi/`, spec in `docs/web-api-spec.md`) instead of TinyFish. Portals are read from their own JSON feeds (about 1 s, full titles and corrigenda), and Bid watch also asks GeM itself whether a closing date moved.
- **Launch blockers:** accounts and per-organisation data isolation (FR-10), durable storage for profiles and assessments, and a configured search provider. Everything else in FR-12 is built. See `docs/launch-checklist.md`.

---

## 1. Functional Requirements

Priority: **MVP** = needed for the core claim; **Next** = after the first validated release; **Later** = only with evidence of demand.

### FR-1 Supplier profile (reusable)

| ID | Requirement | Priority |
|---|---|---|
| FR-1.1 | Create/edit a supplier profile: legal name, entity type, Udyam number, DPIIT recognition, GSTIN, PAN. | MVP |
| FR-1.2 | Record **supplier role** per product line: manufacturer / OEM / authorized reseller (trader) / service provider. This drives relaxation logic (see FR-6.4). | MVP |
| FR-1.3 | Turnover by financial year (last 3-5 FYs), each value tagged with evidence status. | MVP |
| FR-1.4 | Similar-orders register: buyer, product/category, order value, order date, completion status, proof document. | MVP |
| FR-1.5 | OEM authorization register: brand, product/model scope, validity, addressee, document. | MVP |
| FR-1.6 | EMD readiness: available instruments (DD, BG, online), exemption basis claimed (MSE, startup, other). | MVP |
| FR-1.7 | Every fact carries **evidence status**: `declared` (typed in), `document-attached`, `verified`. Declared and verified facts are never merged in the UI or the rules. | MVP |
| FR-1.8 | Document vault with expiry tracking (Udyam, DPIIT, OEM letters, CA certificates). | Next |
| FR-1.9 | Multiple profiles under one account (consultants, associations). | Next |

### FR-2 Tender discovery and selection

| ID | Requirement | Priority |
|---|---|---|
| FR-2.1 | Search tender candidates by keyword/category/buyer (Search API). Results show title, buyer, link, snippet. | MVP |
| FR-2.2 | Label discovery results as metadata only, never as eligibility evidence. | MVP |
| FR-2.3 | Let the user select a candidate, paste a tender URL, or **upload the bid PDF** (fallback when retrieval is blocked). | MVP |
| FR-2.4 | Prefer the official source over mirrors/aggregators when several links exist for one tender. | MVP |
| FR-2.5 | Save/watch tenders and re-run the assessment when the document changes (see FR-8). | Next |
| FR-2.6 | Web discovery beyond GeM runs through the Web API search (several engines in parallel, merged); results name the sites that listed them. | MVP · built |
| FR-2.7 | Other government portals (CPPP, Central eTenders, state GePNIC portals): latest tenders **and latest corrigenda**, read from each portal's JSON feed; rendered page as fallback. | MVP · built |

### FR-3 Retrieval

| ID | Requirement | Priority |
|---|---|---|
| FR-3.1 | Retrieve tender content from a known URL (Fetch API). Support HTML and text-based PDF. | MVP |
| FR-3.2 | Inspect returned **body text**, not just HTTP status. Detect scanned/image-only PDFs, empty bodies, login walls, captchas. | MVP |
| FR-3.3 | Gather the multi-document set where available: notice/NIT, main bid document, additional terms and conditions (ATC), annexures, corrigenda. | MVP |
| FR-3.4 | On any retrieval failure: keep the source link visible, mark affected criteria unresolved, route to manual review. | MVP |
| FR-3.5 | OCR for scanned PDFs. | Later |
| FR-3.6 | Script-driven pages (single-page apps) are rendered in a headless browser only when the static read is an empty shell. | MVP · built |

### FR-4 Extraction (schema-bound, Agent API / LLM)

| ID | Requirement | Priority |
|---|---|---|
| FR-4.1 | Extract the four criteria into a typed schema: threshold, measurement period (e.g. "average of last 3 FYs"), definition of "similar work", number/value of orders, OEM letter scope, EMD amount and form. | MVP |
| FR-4.2 | Extract **conditions and exemptions** attached to each criterion: who is exempt (MSE, startup), what must be uploaded, any statement that exemptions are *not* offered. | MVP |
| FR-4.3 | For each extracted field return: criterion, clause heading, **exact quote**, source URL, page/location. | MVP |
| FR-4.4 | Return "not found" explicitly instead of a guessed value. | MVP |
| FR-4.5 | Extraction never produces a verdict; it only structures evidence. | MVP |

### FR-5 Evidence validation (application code)

| ID | Requirement | Priority |
|---|---|---|
| FR-5.1 | Verify each quote appears in the retrieved text (exact match, then whitespace/OCR-normalised match). Reject on failure. | MVP |
| FR-5.2 | Verify the clause heading and URL correspond to the retrieved source. | MVP |
| FR-5.3 | Cross-check extracted numbers against the quote (e.g. "₹50 lakh" in the quote must equal 5,000,000 in the field). | MVP |
| FR-5.4 | A rejected finding leaves the criterion **unresolved**; it never silently falls back to the model's claim. | MVP |
| FR-5.5 | Log every validation outcome per run for the evaluation harness. | MVP |

### FR-6 Deterministic rules engine (no LLM)

| ID | Requirement | Priority |
|---|---|---|
| FR-6.1 | Per-criterion result: `Met`, `Not met`, `Met via relaxation`, `Unresolved`. | MVP |
| FR-6.2 | Overall verdict: `Eligible`, `Eligible with relaxation`, `Not eligible`, `Needs manual review`, issued only when evidence and coverage conditions hold. | MVP |
| FR-6.3 | Report coverage as **N/4 criteria fully evidence-checked**. | MVP |
| FR-6.4 | Relaxation logic: a relaxation applies only if (a) the tender clause grants it, (b) the supplier's status matches (e.g. MSE vs startup vs neither), (c) the supplier's *role* qualifies, and (d) required proof is present. Otherwise `Unresolved` or `Not met`. | MVP |
| FR-6.5 | Handle tenders that explicitly withhold relaxations. | MVP |
| FR-6.6 | Conflicting or incomplete conditions route to `Needs manual review`; no guessing. | MVP |
| FR-6.7 | Rules versioned and unit-tested against pass / conditional / fail / unknown cases. | MVP |

### FR-7 Report

| ID | Requirement | Priority |
|---|---|---|
| FR-7.1 | One screen per assessment: verdict, N/4, per-criterion cards (requirement, supplier fact + evidence status, rule result, source status). | MVP |
| FR-7.2 | Each decisive finding links to heading, quote and source URL. | MVP |
| FR-7.3 | Missing-documents list and unresolved-conditions list. | MVP |
| FR-7.4 | Persistent scope notice: technical specs, delivery, warranty, certifications and other conditions are **not** checked. | MVP |
| FR-7.5 | Export/share as PDF. | Next |
| FR-7.6 | "What would change this result" per failed or unresolved criterion. | Next |

### FR-8 Monitoring

| ID | Requirement | Priority |
|---|---|---|
| FR-8.1 | Watch a saved bid: a daily web search for the exact bid number plus corrigendum / extension / cancellation words; flag only results that name this bid. | MVP · built |
| FR-8.2 | Each check also asks **GeM itself** whether the bid is still listed and whether its closing date moved. A moved GeM date is a change even when no other site reports it. | MVP · built |
| FR-8.3 | Scheduled runs are stored by the Web API, so results appear without the user opening the page. | MVP · built |
| FR-8.4 | Notify the supplier (email, WhatsApp or webhook) when a watch flags a change. The Web API already sends signed webhooks; delivery to users is not built. | Next |
| FR-8.5 | Re-run the assessment when a corrigendum changes eligibility text; show a clause-level diff. | Next |
| FR-8.6 | Alert the supplier when a previously `Eligible` result changes. | Next |

### FR-9 Evaluation harness (needed to make any accuracy claim)

| ID | Requirement | Priority |
|---|---|---|
| FR-9.1 | Store manually labelled reference sets: four criteria + supporting clauses per tender. | MVP |
| FR-9.2 | Compute citation validity, field completeness, decision agreement, manual-review routing correctness, and timed review comparison. | MVP |
| FR-9.3 | Retain failures; report only observed results. | MVP |

### FR-10 Account, audit, access

- Authentication, per-account data isolation, audit log of assessments (inputs, source snapshot, rule version, outcome). **MVP** for audit log; the rest as standard. **Launch blocker:** there is no login today; profiles and assessments are shared by everyone using the deployment. The account model is specified in `docs/msme-customer-api-context.md`.
- Source snapshot stored per assessment so the result can be reproduced after the live page changes. **MVP**.
- Reviewer actions (approving MSME verification) require an admin token. **Built.**

### FR-11 BidReady Web API (own replacement for TinyFish)

Contract and guarantees: `docs/web-api-spec.md`. Code: `webapi/`.

| ID | Requirement | Priority |
|---|---|---|
| FR-11.1 | `GET/POST /v1/search`: every configured provider (self-hosted SearXNG, Brave, Serper) queried in parallel; results merged, de-duplicated by canonical URL, ranked, with the providers that returned each URL. | MVP · built |
| FR-11.2 | A response deadline (default 4 s): answer with what has arrived; late providers still fill the cache. Partial answers are labelled `partial`; "no results" and "search is down" are distinct. | MVP · built |
| FR-11.3 | `POST /v1/fetch`: pages as markdown with tables and links kept, PDFs as text per page, JSON endpoints parsed (GET or POST, allow-listed headers), up to 10 URLs in parallel. | MVP · built |
| FR-11.4 | Browser rendering only when needed (empty JavaScript shell, or `render: always`); one shared Chromium; images, fonts and media blocked. | MVP · built |
| FR-11.5 | Monitors (`search` and `page` types): cron schedule (at most every 15 min), baseline run, new and changed results, page diffs, stored run history, idempotent create, pause/resume, delete, signed webhooks. | MVP · built |
| FR-11.6 | Uniform envelope: `request_id`, `status` (success, partial, failed), `data`, `warnings`, `errors`, `usage` (provider, cached, duration). | MVP · built |
| FR-11.7 | API keys, per-key rate limits, per-key usage counts (`/v1/usage`), per-key monitor isolation. | MVP · built |
| FR-11.8 | SSRF protection: only public http(s) addresses, checked on every redirect and every browser request. | MVP · built |
| FR-11.9 | BidReady calls the API in-process when `WEBAPI_URL` is unset (no network hop) or over HTTP when it is set. | MVP · built |
| FR-11.10 | Postgres storage for monitors so several API instances can share state (SQLite today, one instance). | Next |
| FR-11.11 | Schema-based extraction (`search_and_extract`), source trust scores, page-version archive. | Later |

### FR-12 Production readiness (public launch)

| ID | Requirement | Status |
|---|---|---|
| FR-12.1 | CORS allow-list (`ALLOWED_ORIGINS`), security headers (HSTS in production, nosniff, frame deny, referrer policy), `no-store` on API responses. | Built |
| FR-12.2 | API docs (`/docs`, `/openapi.json`) hidden in production. | Built |
| FR-12.3 | Per-IP limits on paid or heavy actions: new bid reads (30/h), uploads (20/h), batch checks with new reads (6/h), web searches (120/h), new watches (20/h), manual watch runs (30/h), guest assistant (20/h). | Built (in memory, per instance) |
| FR-12.4 | Upstream failures (GeM dropping the connection, a search provider down) return a clear message, never a 500. | Built |
| FR-12.5 | Health and integration status: `/api/health`, `/api/integrations`, Web API `/healthz`. | Built |
| FR-12.6 | Accounts, sessions and per-organisation isolation (FR-10). | **Blocker, not built** |
| FR-12.7 | Durable storage for profiles, assessments, uploads and watches (today: memory and local files, lost on serverless cold starts). | **Blocker, not built** |
| FR-12.8 | Shared rate-limit store (Redis or the database) so limits hold across instances. | Next |
| FR-12.9 | Error tracking and uptime alerts; structured request logs with request ids. | Next (slow and failing requests are logged today) |
| FR-12.10 | Privacy policy, terms of use, data-deletion workflow; review each portal's terms of use before reading it at scale. | Blocker for public sign-up |

### Explicitly out of scope

Bid preparation or submission, technical specification compliance, price/QCBS estimation, delivery/warranty review, legal advice, any guarantee of acceptance or award.

### Key non-functional constraints

- Reproducibility: same inputs + same snapshot + same rule version = same verdict.
- Latency targets (measured from the Mumbai region where possible): web check p50 under 2 s and p95 under 5 s (two searches in parallel, 4 s provider deadline, 15 min cache); portal read p50 under 1.5 s (measured 1.0-2.4 s from outside India on 9 Dec 2026, cold connections); repeat search or fetch under 50 ms from cache; a new bid read about 20-25 s (AI-bound), so the UI runs it asynchronously.
- Availability: web search, portals and Bid watch degrade independently; none of them can block an eligibility check, and web signals never change a verdict.
- Privacy: supplier financials are sensitive; encrypt at rest, minimise what is sent to third-party APIs. Search queries sent to external providers contain bid numbers and item keywords only, never supplier data.
- Cost per assessment tracked from day one (it decides the pricing floor, see Section 5). The Web API counts searches, fetches, renders and monitor runs per key (`/v1/usage`).
- Security: SSRF guard on every server-side fetch; secrets only in environment variables; reviewer actions behind a token.

---

## 2. Potential Customers

| Segment | Why they would use it | Willingness to pay (my assessment) | Status |
|---|---|---|---|
| **IT-hardware resellers / small system integrators on GeM** (laptops, printers, networking) | Directly the deck's wedge. They bid frequently, depend on OEM letters, and miss on turnover/experience/EMD conditions. | Low to moderate per seller; high volume | Primary |
| **Tender consultants and GeM facilitators** | Serve many clients; one tender x many profiles; save screening time. Likely the best payers per account. | Moderate to high | Strong hypothesis; interview 10+ |
| **MSEs and DPIIT-recognised startups bidding for the first time** | Relaxation rules are confusing, and the benefit applies only if the tender document grants it. | Low; some need guidance more than software | Secondary |
| **Startup incubators and MSME/trade associations, chambers** | Offer the tool to members; see common eligibility gaps in aggregate. | Institutional budgets, slow sales cycles | Hypothesis |
| **OEM channel/partner programs** (laptop/printer/networking vendors) | Their partners need valid authorization letters and bid eligibility; OEMs may sponsor a tool for partners. | Unknown | Hypothesis, unvalidated |
| **Tender-finance lenders (EMD/BG, working capital)** | A pre-screen could reduce lending to bids that are ineligible. | Unknown | Hypothesis, unvalidated |
| **Procurement/CA/legal firms that advise bidders** | Pre-screen as an internal checklist. | Moderate | Hypothesis |

Notes:
- The deck lists suppliers, consultants, associations and support teams. Those are reasonable, but only suppliers and consultants have a clear daily use case.
- Nobody here has been validated. Talking to ~15 real GeM IT sellers and ~5 consultants should come before any segment is committed to.

---

## 3. Competitors

### 3.1 Direct: AI eligibility / go-no-go tools for Indian government tenders

| Product | What they claim to have implemented |
|---|---|
| **TendersAgent** | Multi-portal feed (GeM, CPPP, state, others). AI brief per tender: scope, eligibility, EMD, fee, dates, buyer. Findings **cite the clause** they came from. Bid pipeline, compliance checklist tracked against the tender's eligibility list, document vault with expiry flags, EMD instrument tracking. Higher tiers add an **AI eligibility check**, competitor intelligence, award results and price-to-win data. Listed pricing: free tier (3 AI summaries/month); paid tiers 2,999 / 9,999 / 29,999 per year. |
| **BidShakti** | Daily sweep of GeM and state portals; AI summary; eligibility checks vs your profile; Go/No-Go; **QCBS score estimation**; prepares a ready-to-submit bid pack. |
| **TenderKart** (Bengaluru, Autopilot Labs) | One search across GeM, CPPP, IREPS, state sites (claims 25,000+ new tenders/day). AI answers eligibility questions, builds checklists, gives Go/No-Go. WhatsApp and email alerts. Past results with bidders/winners and competitor bidding history. |
| **TenderMatch AI** (mobile app) | Upload a tender PDF, pick a company profile, get eligibility summary with a **match percentage**. Multiple company profiles under one account. Premium: unlimited analysis, EMD/fee details, filters. |
| **Tendergini** | Positions around discovery, eligibility checks, compliance validation, bid preparation; recommendation engine from contractor profile and past participation. (Early-stage; listed as a prototype in a state startup registry.) |
| **Sahayak AI** (Chrome extension) | GeM-oriented helper: bid tracking, PDF bid analyzer summarising eligibility/turnover/experience/EMD, **Hinglish voice narration**, WhatsApp sharing. Independent of GeM. |

### 3.2 Incumbent discovery platforms (adding AI)

| Product | Notes |
|---|---|
| **Tender247** | Tracks tenders across hundreds of portals. Now markets "agentic AI": AI picks relevant tenders, automates paperwork, shared team view; claims ~90% reduction in bid time (unverified claim). Large brand investment (Anupam Kher campaign, Sept 2026). Plans quarterly market intelligence. |
| **TenderTiger** | Founded 2006, Ahmedabad; tender intelligence/automation. Current AI features not verified. |
| **BidAssist** (OfBusiness) | Launched 2017 as a free aggregator with a recommendation engine. Current feature depth not verified. |
| **TenderDetail** and many SEO aggregator sites (Tender18, InfraLens, etc.) | Alerts and listing pages; some add AI summaries. Commodity discovery. |
| **PageCrawl-style monitors** | Generic page monitors that alert with a diff when eligibility text or dates change. |

### 3.3 The platform and DIY alternatives

- **GeM itself:** bid documents already state structured fields (years of experience, bidder turnover, OEM average turnover, MSE/startup exemption flags, documents required). Sellers see the criteria; the gap is *interpreting them against their own profile*.
- **General-purpose LLMs:** a supplier or consultant can upload a bid PDF to a general AI assistant and ask about eligibility. This is the real baseline BidReady must beat on accuracy and traceability.
- **Human consultants and facilitators:** the current default for many MSEs.

### 3.4 International analogues (not direct competitors)

Tenderbolt (go/no-go analysis, "never invents"), TenderFlow (instant eligibility assessment vs company profile, South Africa), Auftrag.ai (requirement checklist, German/EU), Tendrio, BidFix. They show the feature is standard globally, and that the differentiator has to be local rules knowledge and rigor.

### 3.5 Competitive position (honest read)

- Profile-based AI eligibility, clause citation, Go/No-Go and document checklists **already exist** in the Indian market at low price points.
- Incumbents have discovery breadth (hundreds of portals), alerts, award data and sales muscle. BidReady should not compete there.
- None of the sources I found publish measured accuracy for eligibility decisions. That is an opening, but only if BidReady actually measures and publishes.
- Dec 2026 check: Tender247 now markets AI eligibility summaries, corrigendum tracking and WhatsApp/email alerts across 50,000+ tenders a day (a "from $149/mo" listing is unverified). Tenders Agent keeps the AI eligibility check on its higher-priced plans. BidShakti still lists eligibility assessment, Go/No-Go and QCBS estimation. Corrigendum tracking is therefore also table stakes; BidReady's angle is confirming the change on GeM itself and tying it to a specific supplier's verdict.

### 3.6 Web-data infrastructure (what the Web API replaces and competes with)

These are not competitors for customers; they are the services BidReady could have rented instead of building `webapi/`.

| Service | What it offers | Note for BidReady |
|---|---|---|
| **TinyFish** (previous provider) | Search, Fetch, Monitors and a web agent. Claims 2x faster search than Tavily and higher top-result accuracy than Exa (vendor figures). | Fetch returned `proxy_error` on GeM; Fetch flattened GePNIC tables and dropped most tender titles; monitor runs were only returned at create and run-now; billed per monitor run. |
| **Firecrawl** | Scrape, crawl and search API; open-source core; strong at crawl and batch scale. | General-purpose; no knowledge of tender portals. |
| **Exa, Tavily, Parallel, Linkup, Perplexity Sonar** | Search APIs built for AI agents, returning page content with results. | Per-query pricing; cost grows with every web check and watch. |
| **Brave Search API, Serper, SerpAPI** | Raw web or Google results. | Used by the Web API as optional providers next to self-hosted SearXNG. |
| **PageCrawl and similar monitors** | Page-change alerts with diffs, including for Indian tender portals. | Alert on page text, not on a supplier's eligibility. |

Vendor benchmarks in this space are self-published (TinyFish, Firecrawl and Tavily each rank themselves first); an independent AIMultiple run of 24 configurations did not settle latency or price. Measure on BidReady's own queries before switching providers.

How the Web API is better for this product than renting one of these:
- **Domain sources first.** Government portals are read from the JSON feed their own pages use: about 1 s instead of 3-7 s through TinyFish, with full titles (TinyFish lost most) and the corrigendum list (TinyFish never returned it).
- **Source of truth in the loop.** Bid watch asks GeM whether the closing date moved; generic monitors only see third-party pages.
- **No single provider.** Several search engines in parallel with a deadline; one failing gives a partial answer, not an outage.
- **Cost.** Self-hosted SearXNG has no per-query fee; caching and single-flight stop repeated checks from multiplying calls.
- **Contract stability.** BidReady depends on `webapi.client`, not on a vendor's response shape.

---

## 4. What We Can Implement Differently

Ordered by my view of expected value vs effort. Each is a hypothesis to validate, not a proven advantage.

### 4.1 Relaxation and exemption reasoning (highest value, domain-specific)

Why it matters, from tender documents and policy pages:
- Startup/MSE exemptions from turnover and experience usually appear as clauses in the bid itself, and the exemption applies **only if the tender document grants it**. Some tenders explicitly refuse it (a 2025 Delhi High Court petition challenged exactly this in a GeM call-centre bid).
- In GeM terms, MSE **EMD exemption is limited to manufacturers (goods) and service providers (services); traders are excluded.** An IT-hardware *reseller* may therefore not get EMD relief even with Udyam registration. This directly hits the deck's initial customer segment.
- Exemptions come with "subject to meeting quality and technical specifications" and "upload supporting documents" conditions.

What to build: supplier role in the profile (FR-1.2), a rules table keyed on status x role x clause text, tender-specific denial detection, and explicit "relaxation claimed but proof missing" outcomes. This needs legal/procurement-practitioner review and rule versioning; I am not a lawyer and rules change.

### 4.2 GeM-template-aware hybrid parsing

GeM bid PDFs follow a semi-standard layout with labelled fields (years of past experience, OEM average turnover, MSE/startup exemption flags, documents required from seller). A deterministic parser for the template plus an LLM only for free-text ATC clauses should be cheaper, faster, and more accurate than LLM-only extraction, and reduces dependency on any single provider. Note: the deck's four criteria omit some GeM fields that affect decisions, notably **OEM average turnover**, **past-performance** requirements, and MSE/MII purchase preference. Decide explicitly whether these are in or out of scope.

### 4.3 Verifiable-evidence pipeline as the product

- Per-criterion badge: quote found at page X, number consistent, heading matched.
- Tri-state outcomes with coverage (N/4) and no verdict when coverage is insufficient.
- Stored source snapshot so results are auditable after the page changes.
- Positioning caveat: TendersAgent also claims clause citations, so "we cite sources" alone is not a differentiator. The differentiator is *programmatic validation plus refusal to decide on weak evidence*, and it must be demonstrated with numbers.

### 4.4 Published, reproducible accuracy benchmark

Build the labelled set from public GeM/CPPP tenders and publish citation validity, decision agreement and manual-review routing results, including failures. This turns the deck's "trust standard" into a marketing asset that competitors' unverified claims (e.g. "90% faster") cannot match. Use far more than three PDFs (my suggestion: 30-50 across different buyers and templates) before quoting any percentage.

### 4.5 Gap-closing guidance

Turn `Not met` / `Unresolved` into next steps: "one more similar order needed", "OEM letter must name the offered model", "claimed MSE exemption needs Udyam certificate and the tender grants it", consortium or sub-vendor options where permitted by the tender. This is more useful to a supplier than a verdict alone.

### 4.6 Consultant mode: one tender x many profiles

A matrix showing which of a consultant's clients clear a tender and what each is missing. Multi-profile exists in at least one competitor app, so the value comes from the batch view and per-client gap lists.

### 4.7 Corrigendum-triggered re-assessment

Eligibility text changes via corrigenda and pre-bid responses. Re-run the assessment and show a clause-level diff. Generic page monitors show diffs but do not re-evaluate against a profile.

### 4.8 Declared vs verified supplier facts (Next)

Extract turnover from uploaded CA-certified financials and flag mismatches with typed values; validate Udyam/DPIIT numbers if a reliable public check is available (feasibility not confirmed).

### 4.9 Own web layer tuned for tenders (built Dec 2026)

- Portal feeds instead of page scraping (see 3.6), with corrigenda listed next to tenders.
- GeM-confirmed Bid watch: a change is flagged when GeM's own closing date moves, not only when an aggregator says so.
- Next: watch the portal corrigendum feeds for a saved CPPP/state tender reference, and re-run the eligibility check when a GeM corrigendum is confirmed (4.7). No competitor I found ties a confirmed corrigendum to a per-supplier verdict change.

### Do not compete on

Discovery breadth, alert volume, award/price-to-win data, bid-pack generation, or Hindi/WhatsApp UX as a headline (competitors are ahead or already have it). Add them later as table stakes if needed.

---

## 5. Risks and Reality Check

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Crowded category, low price anchors** | Free tiers and ~₹3k-30k/year plans already include AI eligibility. A narrow 4-criterion pre-screen may not support standalone pricing. | Position on proven accuracy and relaxation handling; consider consultant-tier pricing; treat this as possibly a feature rather than a company. |
| **Retrieval reliability** | GeM and state portals may use logins, captchas or rate limits; scanned PDFs are common. If retrieval fails often, "Needs manual review" becomes the typical result and the product loses value. | Measure retrieval success on real tenders in week 1; keep PDF upload fallback; check each portal's terms of use before scraping. |
| **Provider dependency** | Until Dec 2026 the pipeline relied on three TinyFish endpoints. | Replaced by BidReady's own Web API with several search providers behind one contract; the deterministic GeM parser and portal feeds need no third party. Remaining dependency: at least one search provider must be configured. |
| **Portal and site changes** | The GePNIC portals moved to a script-driven home page in late 2026; the old page parser would have found nothing from any provider. | Feed first, rendered page as fallback, tests on saved real samples; watch `/api/portals` results for sudden zero counts. |
| **Launching without accounts** | Anyone with the URL can edit the shared sample profiles and trigger paid reads. | Accounts and durable storage before public sign-up (FR-12.6, FR-12.7); per-IP limits until then. |
| **Over-reading the verdict** | "Eligible on 4/4" may be read as "will be accepted". Tenders also reject on technical, delivery and documentation grounds. | Persistent scope banner; wording such as "appears to meet configured criteria"; no award language. |
| **Rules go stale or are wrong** | Relaxation policy and GeM terms change; a wrong rule can cost a supplier a bid or EMD. | Version rules; practitioner review; show rule version in the report; fail to manual review when unsure. |
| **Evaluation too small** | Three PDFs cannot support accuracy claims or find edge cases. | Larger labelled set (FR-9), with failures retained. |
| **Profile data entry friction** | If setting up the profile takes long, users bounce. | Prefill from uploaded documents; start with minimal fields. |
| **Unvalidated customers** | Segments in Section 2 are inferred, not interviewed. | Customer discovery before scaling the build. |

**Recommended next steps (highest leverage first):**
1. Test retrieval on 20 real GeM IT-hardware bid documents and record how many yield usable text.
2. Build the GeM-template parser and the relaxation rules (4.1, 4.2); these are the least copyable pieces.
3. Label 30+ tenders and publish the benchmark (4.4).
4. Interview 15 resellers and 5 consultants about what they pay for today and what errors cost them.

---

## 6. Sources

Competitor and market information (vendor/marketing/press; unverified by testing):
- TendersAgent pricing and features: https://www.getapp.com/all-software/a/tenders-agent/ and https://www.getapp.ca/software/2144201/tenders-agent
- BidShakti: https://yourstory.com/companies/bidshakti and https://www.saasworthy.com/product/bidshakti
- TenderKart: https://yourstory.com/companies/tenderkart
- TenderMatch AI: https://mwm.ai/apps/tendermatch/6777931474
- Sahayak AI: https://chromewebstore.google.com/detail/baffilhpagolnhhfhaeaniaiagjgibcf
- Tendergini listing: https://www.startinup.up.gov.in (Startup UP registry entry)
- Tender247: https://yourstory.com/2026/09/tender247-brings-anupam-kher-board-expand-access-indias-rs-70-lakh-cr-tender-market
- TenderTiger: https://www.cbinsights.com/company/tendertiger
- BidAssist (launch, 2017): https://www.ofbusiness.com/press-media/ofbusiness-launches-bidassist-com-a-sme-business-opportunity-platform/4383
- TenderDetail: https://www.tenderdetail.com/blogdetail/how-to-bid-in-gem-portal/90
- PageCrawl monitoring: https://pagecrawl.io/tools/india-government-tender-monitoring.html and https://pagecrawl.io/blog/india-government-tender-monitoring
- Tender247 features (Dec 2026 listing): https://www.positioniseverything.net/tools/tender247/
- Tenders Agent plans (Dec 2026): https://www.getapp.com/all-software/a/tenders-agent/
- AI tender discovery overview (vendor blog): https://tenderdekho.com/blog/ai-government-tender-discovery-india-2026

Web-data providers (vendor-published comparisons; unverified):
- TinyFish comparisons: https://www.tinyfish.ai/compare and https://www.tinyfish.ai/compare/tinyfish-vs-tavily
- Firecrawl on TinyFish and search APIs: https://www.firecrawl.dev/alternatives/firecrawl-vs-tinyfish and https://firecrawl.dev/blog/best-web-search-apis
- Independent benchmark of search APIs: https://aimultiple.com/tavily-alternatives
- Firecrawl alternatives overview: https://www.vellum.ai/blog/best-firecrawl-alternatives
- International analogues: https://www.tenderbolt.ai/en/features/analysis, https://www.tenderflow.co.za, https://auftrag.ai/en/features

Eligibility and relaxation rules (check current originals before encoding):
- Sample GeM bid with MSE/startup exemption fields: https://iitk.ac.in/data/tender/file/GeM-Bidding-7909234-30-05-25.pdf and https://www.iitk.ac.in/cc/images/Tenders/GeM-Bidding-3070919-21-01-22.pdf
- MSE EMD exemption limited to manufacturers/service providers, traders excluded: https://tenders.sctimst.ac.in/resources/B_2022-23_2026.pdf
- DPIIT startup relaxations apply only if the tender grants them: https://echai.ventures/startingup/selling-to-government/i-m-a-dpiit-recognised-startup-what-procurement-relaxations-do-i-actually-get
- Delhi High Court matter on a tender withholding MSME/startup relaxations: https://delhihighcourt.nic.in/app/showFileJudgment/59417022026CW150352025_185416.pdf
