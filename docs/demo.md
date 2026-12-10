# BidReady demo script (about 3½ minutes)

Before you start, the server must be running (`python -m uvicorn backend.main:app --port 8000`). Open http://localhost:8000/app.html.
Bids are real open GeM bids. The supplier, Northstar IT Supplies, is a sample business, because real company financials aren't public.

## 1. Overview (20 s)
"These are real, open GeM bids: 23 in the library, read and checked. The chart shows verdicts by category. The top gaps are too few years of similar supply, a missing OEM authorisation, and resellers assuming the MSE EMD exemption applies to them."

## 2. Supplier profile (20 s)
Open **Supplier profile**: Northstar IT Supplies, Bengaluru.
"One reusable profile: an average turnover of Rs 44.7 L, Lenovo and HP letters, Rs 1 L for EMD, and Udyam MSE registration. Every fact is marked declared, document or verified. Northstar is a **reseller**. Remember that."

## 3. A real bid, Not eligible (60 s)
**New assessment** → **Bid library** → **Core Switch, Distribution Switch… · GGSIP University · GEM/2026/B/8096659** → **Run eligibility check**.
While it runs: "Search on GeM BidPlus. Stage 2, in blue, is our Web API: it searches our own tender index for this exact bid number. Then our code downloads the bid PDF. The GeM parser reads the labelled fields and Google AI reads the full terms. Our code checks every quote is on its page and the numbers match, and fixed rules decide. The AI never makes the call."
Report: **Not eligible**, 4/4 evidence-checked:
- Turnover: Rs 44.7 L against the Rs 60 L required (p. 3).
- Experience: 0 of 3 years of networking supply (p. 4).
- OEM authorisation: required, and Northstar has none for networking (p. 4).
- EMD: Rs 3,64,542, and the bid's own clause says *"only manufacturers for goods and Service Providers for Services are eligible for exemption from EMD. Traders are excluded"* (p. 5).

"Northstar has Udyam, so most tools would call the EMD exempt. The bid itself says traders are excluded."
Open a criterion's **more clauses from this bid · read by Google AI, quotes verified**. "The AI-extracted quotes were found word for word in the document."

## 4. What changed · Web API (40 s)
Still on the GGSIP report, scroll to **Update check** (it sits above the criteria; the blue tag counts listings and signals, e.g. **7 listings · 4 signals**).
"Before you bid, you want to know if anything changed. We check our index for this bid, and only results naming this exact bid number count."
*Before the demo:* the saved check is reused for 12 hours, after which the next check re-runs against our own index, where listings on other sites will not appear, and the counts may change. Run this bid once on the morning of the demo and use the numbers it shows.
Read the **tenderlelo.com** signal: *"2 corrigenda · last on 23 Oct 2026. Deadline moved 26 Oct→23 Nov … extended once."*
"tenderlelo shows two corrigenda and a deadline that moved from 26 October to 23 November. That's a signal to check on GeM, not a verdict; the eligibility result doesn't change."
Click **Watch this bid for corrigenda**. The toast says **Already watching GEM/2026/B/8096659** (it is watched already, so no duplicate monitor is made).
Sidebar → **Monitoring → Bid watch**: the GGSIP bid card, **Change detected**, daily schedule. "Bid watch searches the web for every watched bid daily, and asks GeM whether its closing date moved." Point at the **tender18.com** and **tenderlelo.com** results. Don't read the minaions.yugasa.org result: it's that site's menu text ("Corrigendum (if any)").
Sidebar → **Other portals** → **Tamil Nadu**: about **1 s** fetch time, **10** latest tenders with titles, and the **Latest corrigenda** table below. "We read each portal's own tender feed, so titles and corrigenda come through. Discovery only: CPPP documents sit behind a captcha, so eligibility is checked on GeM bids." **Read live** is free and safe to press.

## 5. A relaxation that really applies (30 s)
New assessment → **2 MP CCTV Cameras, 16 Channel NVR… · Indian Navy · GEM/2026/B/8166784** → Run.
Report: **Eligible with relaxation**.
- Turnover and OEM: Not required by this bid.
- EMD: not required.
- Experience: Northstar has no CCTV history, but the bid grants MSE relaxation of experience, and the Udyam certificate is on file.

"A relaxation counts only when the bid grants it, the supplier qualifies and the proof is there."

## 6. Live GeM (25 s)
New assessment → **Live GeM** → search **laptop**. "Hundreds of open laptop bids on GeM right now." Pick one marked **Read & assess** (not already in the library). "BidReady downloads it, reads it and runs the rules in about twenty seconds."

## 7. Consultant view (15 s)
**Consultant view** → the GGSIP University switch bid. "One bid, every client. Only one of four can bid, Meridian, and the screen lists what each of the others is missing."

## 8. Audit log and close (10 s)
**Audit log**. "Every check is recorded with its rule version, 2026.10-r4. Same bid, same profile, same rules: same verdict."

## Backup answers
- *Is this real data?* The bids are real open GeM bids, downloaded from bidplus.gem.gov.in. The supplier profiles are sample businesses, because real company financials aren't public.
- *Where's the AI?* Google AI reads uncached bid terms and returns exact quotes with page numbers; across the stored library, all 380 quotes were verified on their pages. The decision is made by fixed rules, so every verdict is explainable and reproducible.
- *What runs the web search and monitoring?* BidReady's own Web API (`webapi/`). Search looks through our own tender index (the **Tender search** tab) and runs the update check on every assessed bid. Monitors run Bid watch. Fetch reads the other government portals from their own feeds. It queries several search engines in parallel, so one engine failing does not stop it, and it never decides eligibility.
- *Can a web signal be wrong?* Yes, which is why it's shown with its snippet and link for a person to check, and never changes the verdict. Example of a real mismatch: for GEM/2026/B/8000329, tender247 shows a deadline of 15-09-2026 while GeM says 27 Feb 2027.
- *What does it cost to run?* Google AI usage depends on the selected model and account billing. Each read is cached, so re-assessing is free.
- *What isn't checked?* Technical specs, delivery and warranty. Two conditions are listed for a person instead of decided: the past-performance percentage (some bids print it in a non-text font) and the OEM's turnover.
