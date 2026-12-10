"""BidReady API. Run from the repo root: python -m uvicorn backend.main:app --port 8000"""

from . import config

import copy
import importlib
import json
import os
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import hmac
import logging

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from webapi import client as webapi_client

from . import ai, data, library, pipeline, ratelimit, rules, sources
from .extract import build_tender, public_tender

ROOT = config.ROOT
STORE = Path(__file__).resolve().parent / "store.json"
UPLOADS = Path(__file__).resolve().parent / "uploads"
IST = timezone(timedelta(hours=5, minutes=30))

log = logging.getLogger("bidready")
PRODUCTION = os.environ.get("BIDREADY_ENV", "").lower() == "production"
# Browsers may call the API only from these origins. Same-origin use (the bundled frontend) needs no entry.
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "" if PRODUCTION else "*").split(",") if o.strip()]

app = FastAPI(title="BidReady API", version=rules.RULE_VERSION,
              docs_url=None if PRODUCTION else "/docs", redoc_url=None, openapi_url=None if PRODUCTION else "/openapi.json")
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["GET", "POST", "PUT", "DELETE"],
                   allow_headers=["Content-Type", "X-Admin-Token"])


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    t0 = time.perf_counter()
    resp = await call_next(request)
    h = resp.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if PRODUCTION:
        h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if request.url.path.startswith("/api/"):
        h.setdefault("Cache-Control", "no-store")
        ms = int((time.perf_counter() - t0) * 1000)
        if ms > 3000 or resp.status_code >= 500:
            log.warning("%s %s -> %s in %d ms", request.method, request.url.path, resp.status_code, ms)
    return resp


def _admin(request: Request):
    """Reviewer-only routes. Set ADMIN_TOKEN and send it as X-Admin-Token. Without ADMIN_TOKEN the route stays open
    for local demos, and is refused in production."""
    want = os.environ.get("ADMIN_TOKEN", "").strip()
    if not want:
        if PRODUCTION:
            raise HTTPException(403, "Reviewer actions are disabled: ADMIN_TOKEN is not configured.")
        return
    got = request.headers.get("x-admin-token") or ""
    if not hmac.compare_digest(got, want):
        raise HTTPException(403, "Reviewer token required.")



@app.on_event("startup")
def _start_web_api():
    """In-process Web API on a long-running server: keep the search index fresh and run due Bid watches.
    Not on Vercel (no background threads; /api/cron/web-monitors does it) and not when the Web API is separate."""
    from webapi import config as web_config, monitors as web_monitors
    if web_config.SCHEDULER == "on" and webapi_client.mode() == "local" and not os.environ.get("VERCEL"):
        web_monitors.start_scheduler()


TENDERS = library.load()
PROFILES = {p["id"]: p for p in data.fresh_profiles()}
ASSESSMENTS = {}
_counter = {"assessment": 0}
_lock = threading.Lock()


def public(obj):
    """Drop internal keys (leading underscore) before returning JSON."""
    if isinstance(obj, dict):
        return {k: public(v) for k, v in obj.items() if not k.startswith("_")}
    if isinstance(obj, list):
        return [public(v) for v in obj]
    return obj


def tender_summary(t):
    return public({k: v for k, v in t.items() if k != "clauses"})


def _save():
    try:
        STORE.write_text(json.dumps({"profiles": PROFILES}, indent=1), encoding="utf-8")
    except Exception:
        pass


def _load():
    if STORE.exists():
        try:
            PROFILES.update(json.loads(STORE.read_text(encoding="utf-8")).get("profiles", {}))
        except Exception:
            pass


def _verification_requirements(profile):
    """Return onboarding requirements without exposing stored file contents."""
    docs = profile.get("documents") or []
    names = " ".join(str(d.get("name") or "").lower() for d in docs if isinstance(d, dict)
                     and d.get("review_status") in (None, "pending", "approved", "verified"))
    required = ["GST registration", "PAN", "CA turnover certificate", "Order completion certificates"]
    if profile.get("udyam_mse"):
        required.append("Udyam certificate")
    if profile.get("oem_letters"):
        required.append("OEM authorisation")
    missing = [r for r in required if r.lower() not in names]
    fields = {
        "legal identity": bool(profile.get("name") and profile.get("city") and profile.get("entity_type") and profile.get("gstin")),
        "role": profile.get("role") in ("reseller", "manufacturer", "service_provider"),
        "three financial years": len(profile.get("turnover") or []) >= 3,
        "past experience": bool(profile.get("orders")),
        "supporting documents": not missing,
    }
    missing_fields = [k for k, ok in fields.items() if not ok]
    return {"required_documents": required, "missing_documents": missing,
            "missing_fields": missing_fields, "complete": not missing_fields,
            "uploaded_documents": sum(1 for d in docs if isinstance(d, dict) and d.get("review_status") in ("pending", "approved", "verified"))}


def _profile_view(profile):
    out = copy.deepcopy(profile)
    out["verification"] = _verification_requirements(profile)
    return out




def _kb(n):
    return f"{n / 1024:,.0f} KB"


def stages_for(tender, validation_logs, bad, result, profile, eval_ms):
    """What actually happened for this tender, from the records made when it was searched, fetched and read."""
    src = tender.get("_source") or {}
    log = tender.get("_log") or {}
    s = []
    if src.get("search"):
        q = src["search"]
        found = (f"{q['total']:,} open bids · {q.get('ms', 0)} ms" if q.get("total")
                 else f"library snapshot of {((src.get('fetch') or {}).get('snapshot') or '')[:10] or 'a past search'}")
        s.append(pipeline.stage("search", "Search", "GeM + Web API", "ok", q.get("ms") or 0,
                                [f"POST bidplus.gem.gov.in/all-bids-data q=\"{q.get('keyword')}\" status=ongoing · {found}",
                                 f"selected {tender['bid']} · closes {tender.get('closes')}"]))
    elif tender["id"].startswith("u-"):
        s.append(pipeline.stage("search", "Search", "Upload", "ok", 1, [f"document uploaded by the user ({src.get('filename', 'PDF')})"]))
    else:
        s.append(pipeline.stage("search", "Search", "GeM + Web API", "ok", 0, [f"bid {tender['bid']} opened by its GeM document link"]))

    f = src.get("fetch") or {}
    img = (tender.get("docs") or [{}])[0].get("image_only_pages") or []
    flog = []
    if f.get("url"):
        flog.append(f"GET {f['url'].replace('https://', '')} 200 · {_kb(f.get('bytes', 0))} · {f.get('ms', 0)} ms")
    flog.append(f"{tender['pages']} pages · {sum(len(p) for p in tender.get('_pages', [])):,} characters of text")
    if img:
        flog.append(f"warn page(s) {', '.join(map(str, img))} image-only, no extractable text")
    if f.get("snapshot"):
        flog.append(f"stored snapshot from {f['snapshot'][:10]} (sha256 {f.get('sha256', '')[:12]}) · verdict is pinned to this text")
    s.append(pipeline.stage("fetch", "Fetch", "Our code", "warn" if img else "ok", f.get("ms", 0), flog))

    gem_fields = sum(1 for v in (tender.get("_gem") or {}).values() if v)
    a = log.get("ai") or {}
    elog = [f"GeM template parser · {gem_fields} labelled fields read with exact quotes" if tender.get("_is_gem")
            else "not a GeM template document · relying on AI extraction"]
    if a.get("error"):
        elog.append(f"warn Google AI extraction unavailable: {a['error']}")
    else:
        model_name = str(a.get("model") or "")
        reader = ("Previously cached AI read" if model_name not in (ai.model(), ai.fallback_model())
                  else f"Google AI {model_name}")
        elog.append(f"{reader} read the full text · {a.get('returned', 0)} eligibility clauses · "
                    + (f"{a.get('ms', 0):,} ms (cached)" if a.get("cached") else f"{a.get('ms', 0):,} ms"))
        elog.append(f"{a.get('verified', 0)} quotes verified verbatim · {a.get('rejected', 0)} rejected")
    for key, name in pipeline.CRITERIA:
        c = (tender.get("clauses") or {}).get(key)
        elog.append(f"  {name}: " + (f"\"{c['heading']}\" · p. {c['page']} · {c.get('source')}" if c else "not in this bid"))
    s.append(pipeline.stage("extract", "Extract", "Parser + AI", "warn" if a.get("error") else "ok",
                            (a.get("ms") or 0) if not a.get("cached") else 40, elog))

    s.append(pipeline.stage("validate", "Validate", "Our code", "warn" if bad else "ok", 12, validation_logs))
    ev = [f"rules engine {rules.RULE_VERSION} · deterministic · 4 criteria vs {profile['name']} ({profile['role'].replace('_', ' ')})"]
    ev += [f"  {c['name']:<18} -> {c['status'].upper()}" for c in result["criteria"]]
    ev.append(f"verdict {result['verdict']} · coverage {result['coverage']}/4")
    s.append(pipeline.stage("evaluate", "Evaluate", "Our code", "ok", eval_ms, ev))
    s.append(pipeline.stage("report", "Report", "UI", "ok", 60,
                            [f"report ready · {result['coverage']}/4 criteria evidence-checked · {len(result['missing_docs'])} documents to gather"]))
    return s


def _signals_module():
    try:
        return importlib.import_module("backend.signals")
    except ImportError:
        return None


def web_check(tender, live):
    """Web API search: where else this bid is listed, and any corrigendum / extension / cancellation signals."""
    mod = _signals_module()
    if not mod:
        return None
    try:
        return mod.web_signals(tender, live=live)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"[:200]}


def web_stage(sig):
    if not sig:
        return None
    if sig.get("error"):
        return pipeline.stage("watch", "Update check", "Web API", "warn", sig.get("ms") or 0,
                              [f"warn tender search unavailable: {sig['error']}"])
    sites = [x.get("site") for x in sig.get("listed_on") or []]
    logs = [f"tender search q={sig.get('query', '')} · {sig.get('ms', 0):,} ms (2 queries)" + (" (cached)" if sig.get("cached") else ""),
            f"listed on {len(sites)} other site(s)" + (f": {', '.join(sites[:6])}" if sites else "")]
    for s in (sig.get("signals") or [])[:4]:
        logs.append(f"warn {s.get('kind')} signal on {s.get('site')}: {s.get('detail') or ''}".strip())
    if not sig.get("signals"):
        logs.append("ok no corrigendum, extension or cancellation signal found")
    return pipeline.stage("watch", "Update check", "Web API", "warn" if sig.get("signals") else "ok",
                          0 if sig.get("cached") else (sig.get("ms") or 0), logs)


def assess(tender, profile, created_at=None, store=True, kind="check", live_web=True):
    t0 = time.perf_counter()
    validations, vlogs, bad = pipeline.run_validation(tender)
    result = rules.evaluate(tender, profile, validations)
    eval_ms = max(1, round((time.perf_counter() - t0) * 1000))
    stages = stages_for(tender, vlogs, bad, result, profile, eval_ms)
    sig = web_check(tender, live=live_web)
    ws = web_stage(sig)
    if ws:
        stages.insert(1, ws)
    with _lock:
        _counter["assessment"] += 1
        aid = _counter["assessment"]
    a = {
        "id": f"a-{aid:04d}",
        "created_at": (created_at or datetime.now(IST)).isoformat(timespec="seconds"),
        "rule_version": rules.RULE_VERSION,
        "kind": kind,
        "seconds": round(sum(st["ms"] for st in stages) / 1000, 1),
        "tender": public_tender(tender),
        "profile": {"id": profile["id"], "name": profile["name"], "role": profile["role"]},
        "verdict": result["verdict"], "coverage": result["coverage"],
        "stages": stages, "criteria": result["criteria"],
        "missing_docs": result["missing_docs"], "unresolved": result["unresolved"],
        "scope_notice": result["scope_notice"],
        "web": sig,
    }
    if store:
        ASSESSMENTS[a["id"]] = a
    return a


def _screen_library():
    """Real assessments, run at start-up: the default supplier against every open bid in the library."""
    now = datetime.now(IST)
    p = PROFILES["p-northstar"]
    for i, t in enumerate(sorted(TENDERS.values(), key=lambda t: t.get("closes") or "")):
        if t.get("status") == "open":
            assess(t, p, created_at=now - timedelta(seconds=len(TENDERS) - i), kind="screen", live_web=False)


_load()
_screen_library()




@app.get("/api/health")
def health():
    return {"ok": True, "rule_version": rules.RULE_VERSION, "mode": config.MODE, "live_search": True,
            "ai_extraction": ai.available(), "ai_model": ai.model(), "ai_fallback_model": ai.fallback_model(),
            "tenders": len(TENDERS), "web_api": webapi_client.mode()}


@app.get("/api/stats")
def stats():
    items = list(ASSESSMENTS.values())
    v = Counter(a["verdict"] for a in items)
    today = datetime.now(IST).date()
    by_day = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        c = Counter(a["verdict"] for a in items if a["created_at"][:10] == d.isoformat())
        by_day.append({"day": d.isoformat(), "eligible": c["eligible"], "relaxed": c["eligible_relaxation"],
                       "review": c["manual_review"], "not_eligible": c["not_eligible"]})
    by_cat = {}
    for a in items:
        c = by_cat.setdefault(a["tender"]["category"], Counter())
        c[a["verdict"]] += 1
    gaps = Counter(cr["_gap"] for a in items for cr in a["criteria"] if cr.get("_gap"))
    open_t = [t for t in TENDERS.values() if t.get("status") == "open"]

    reads = [((t.get("_source") or {}).get("fetch", {}).get("ms") or 0) + (((t.get("_log") or {}).get("ai") or {}).get("ms") or 0)
             for t in TENDERS.values() if ((t.get("_log") or {}).get("ai") or {}).get("ms")]
    return {
        "assessments": len(items),
        "eligible": v["eligible"] + v["eligible_relaxation"],
        "eligible_relaxation": v["eligible_relaxation"],
        "manual_review": v["manual_review"],
        "not_eligible": v["not_eligible"],
        "avg_seconds": round(sum(a["seconds"] for a in items) / len(items), 1) if items else 0,
        "first_read_seconds": round(sum(reads) / len(reads) / 1000, 1) if reads else None,
        "tenders_tracked": len(TENDERS),
        "open_tenders": len(open_t),
        "verdicts_by_day": by_day,
        "verdicts_by_category": [{"category": k, "eligible": c["eligible"], "relaxed": c["eligible_relaxation"],
                                  "review": c["manual_review"], "not_eligible": c["not_eligible"]}
                                 for k, c in sorted(by_cat.items(), key=lambda x: -sum(x[1].values()))],
        "top_gaps": [{"gap": g, "count": n} for g, n in gaps.most_common(5)],
        "ai": {"available": ai.available(), "model": ai.model()},
    }


@app.get("/api/tenders")
def list_tenders(q: str = ""):
    words = q.lower().split()
    out = []
    for t in sorted(TENDERS.values(), key=lambda t: (t.get("status") != "open", t.get("closes") or "")):
        hay = " ".join(str(t.get(k) or "") for k in ("bid", "title", "buyer", "portal", "category", "snippet")).lower()
        if all(w in hay for w in words):
            out.append(tender_summary(t))
    return out


def _tender(tid):
    t = TENDERS.get(tid)
    if t:
        return t
    m = re.fullmatch(r"g-(\d+)", tid or "")
    if m:
        return _ingest_doc(m.group(1))
    raise HTTPException(404, f"tender {tid} not found")


def _profile(pid):
    p = PROFILES.get(pid)
    if not p:
        raise HTTPException(404, f"profile {pid} not found")
    return p


@app.get("/api/tenders/{tid}")
def get_tender(tid: str):
    return public_tender(_tender(tid))




@app.get("/api/gem-search")
def gem_search(q: str = "laptop", page: int = 1):
    """Open bids on GeM right now (GeM BidPlus public search)."""
    q = q.strip() or "laptop"
    try:
        res = sources.search_gem_bids(q, page=page)
    except sources.SourceError as e:
        return {"ok": False, "error": str(e)}
    for b in res["bids"]:
        b["in_library"] = f"g-{b['doc_id']}" in TENDERS
        b["category"] = data.category_of(b["items"])
    return {"ok": True, "source": "gem-bidplus", "query": q, "total": res["total"], "ms": res["ms"], "bids": res["bids"]}


def _ingest_doc(doc_id, search=None):
    tid = f"g-{doc_id}"
    if tid in TENDERS:
        return TENDERS[tid]
    url = sources.gem_document_url(doc_id)
    try:
        doc = sources.download(url)
    except sources.SourceError as e:
        raise HTTPException(502, f"Could not fetch the bid document: {e}") from e
    if doc["bytes"][:5] != b"%PDF-":
        if b"blocked due to Security" in doc["bytes"]:

            raise HTTPException(503, "GeM is blocking document downloads from this server right now. Pick a bid from "
                                     "the Bid library, or download the PDF from GeM in your browser and use Upload bid PDF.")
        raise HTTPException(422, "GeM did not return a PDF for this bid (it may have been withdrawn).")
    t, _ = build_tender(doc["bytes"], url, meta=search or {}, tid=tid)
    t["_source"] = {"search": search.get("_search") if search else None,
                    "fetch": {"url": url, "bytes": len(doc["bytes"]), "ms": doc["ms"]}}
    TENDERS[tid] = t
    return t


@app.post("/api/tenders/ingest")
def ingest(body: dict, request: Request):
    """Fetch and read a real GeM bid: {doc_id} or {url: ".../showbidDocument/<id>"}."""
    doc_id = str(body.get("doc_id") or sources.gem_doc_id(body.get("url")) or "")
    if not doc_id.isdigit():
        raise HTTPException(422, "Give a GeM bid document id or a bidplus.gem.gov.in/showbidDocument/<id> link.")
    if f"g-{doc_id}" not in TENDERS:  # a new read costs a GeM download and an AI call; library bids stay free
        ratelimit.enforce(request, "new-read", NEW_READS_PER_HOUR,
                          "Too many new bid reads from this address; try again in an hour or pick a bid from the library.")
    meta = {k: body.get(k) for k in ("bid", "items", "ministry", "end") if body.get(k)}
    if body.get("keyword"):
        meta["_search"] = {"keyword": body["keyword"], "total": body.get("total"), "ms": body.get("search_ms", 0)}
    t = _ingest_doc(doc_id, meta)
    return public_tender(t)


@app.post("/api/upload")
async def upload(request: Request, file: UploadFile = File(...)):
    ratelimit.enforce(request, "upload", 20, "Too many uploads from this address; try again in an hour.")
    raw = await file.read()
    if raw[:5] != b"%PDF-":
        raise HTTPException(422, "Please upload a PDF tender document.")
    if len(raw) > 15_000_000:
        raise HTTPException(413, "PDF is larger than 15 MB.")
    t0 = time.perf_counter()
    t, _ = build_tender(raw, f"uploaded:{file.filename}", meta={})
    t["_source"] = {"filename": file.filename,
                    "fetch": {"bytes": len(raw), "ms": int((time.perf_counter() - t0) * 1000)}}
    TENDERS[t["id"]] = t
    return public_tender(t)


@app.get("/api/live-search")
def live_search(request: Request, q: str = ""):
    """Tender discovery through the Web API search: metadata only, never eligibility evidence."""
    if not q.strip():
        return {"ok": False, "error": "empty query"}
    if len(q) > 200:
        return {"ok": False, "error": "query is longer than 200 characters"}
    ratelimit.enforce(request, "web-search", 120, "Too many searches from this address; try again in an hour.")
    try:
        res = sources.web_search(q)
    except sources.SourceError as e:
        return {"ok": False, "error": str(e)}
    fields = ("position", "site_name", "snippet", "title", "url", "date")
    results = []
    for r in res["results"]:
        item = {k: r.get(k) for k in fields if r.get(k) is not None}
        item["gem_doc_id"] = sources.gem_doc_id(r.get("url"))
        results.append(item)
    return {"ok": True, "source": "web-search", "query": q, "results": results, "ms": res["ms"], "cached": res.get("cached", False)}




@app.get("/api/profiles")
def list_profiles():
    return [_profile_view(p) for p in PROFILES.values()]


@app.get("/api/profiles/{pid}")
def get_profile(pid: str):
    return _profile_view(_profile(pid))


@app.put("/api/profiles/{pid}")
def put_profile(pid: str, body: dict):
    body = copy.deepcopy(body)
    body["id"] = pid
    base = PROFILES.get(pid, {})
    for k, default in (("name", "Unnamed supplier"), ("role", "reseller"), ("turnover", []), ("orders", []),
                       ("oem_letters", []), ("documents", []), ("emd_funds_lakh", 0), ("udyam_mse", False), ("dpiit", False)):
        body.setdefault(k, base.get(k, default))
    for k in ("account_email", "account_type", "onboarding_status", "verification_status", "verification_submitted_at",
              "verification_due_at", "verification_reviewed_at", "verification_notes"):
        if k in base:
            body.setdefault(k, base[k])
    if body["role"] not in ("reseller", "manufacturer", "service_provider"):
        raise HTTPException(422, "role must be reseller, manufacturer or service_provider")

    for key in ("turnover", "orders", "oem_letters"):
        stored = [r for r in base.get(key, []) if isinstance(r, dict)]
        for row in body.get(key) or []:
            if not isinstance(row, dict):
                continue
            facts = {k: v for k, v in row.items() if k != "evidence"}
            match = next((s for s in stored if {k: v for k, v in s.items() if k != "evidence"} == facts), None)
            row["evidence"] = match.get("evidence", "declared") if match else "declared"
    if base.get("account_type") != "demo" and body != base:
        body["onboarding_status"] = "draft"
        body["verification_status"] = "not_submitted"
        body.pop("verification_submitted_at", None)
        body.pop("verification_due_at", None)
    PROFILES[pid] = body
    _save()
    return _profile_view(body)


@app.post("/api/profiles/{pid}/verification-documents")
async def upload_verification_document(pid: str, file: UploadFile = File(...), doc_type: str = "general"):
    """Store an onboarding document as pending manual review."""
    p = _profile(pid)
    raw = await file.read()
    if not raw:
        raise HTTPException(422, "The uploaded document is empty.")
    if len(raw) > 15_000_000:
        raise HTTPException(413, "Document is larger than 15 MB.")
    allowed = {"application/pdf", "image/jpeg", "image/png"}
    if file.content_type not in allowed:
        raise HTTPException(422, "Upload a PDF, JPG, or PNG document.")
    safe_pid = re.sub(r"[^A-Za-z0-9_-]", "", pid)
    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", file.filename or "document")
    folder = UPLOADS / safe_pid
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{secrets.token_hex(6)}-{safe_name}"
    path.write_bytes(raw)
    p.setdefault("documents", []).append({
        "name": file.filename or "Uploaded document",
        "type": doc_type,
        "status": "pending_review",
        "review_status": "pending",
        "uploaded_at": datetime.now(IST).isoformat(timespec="seconds"),
        "size_bytes": len(raw),
        "storage_key": str(path.relative_to(UPLOADS)),
    })
    p["onboarding_status"] = "draft"
    p["verification_status"] = "not_submitted"
    _save()
    return _profile_view(p)


@app.post("/api/profiles/{pid}/submit-verification")
def submit_verification(pid: str):
    p = _profile(pid)
    req = _verification_requirements(p)
    if not req["complete"]:
        raise HTTPException(422, {"message": "Complete the MSME profile before submitting.", "missing": req})
    submitted = datetime.now(IST)
    p["onboarding_status"] = "submitted"
    p["verification_status"] = "pending_review"
    p["verification_submitted_at"] = submitted.isoformat(timespec="seconds")
    p["verification_due_at"] = (submitted + timedelta(hours=12)).isoformat(timespec="seconds")
    p["verification_notes"] = "Documents submitted for manual review. Review may take up to 12 hours."
    _save()
    return _profile_view(p)


@app.post("/api/profiles/{pid}/verification-review")
def review_verification(pid: str, body: dict, request: Request):
    """Reviewer action. Protected by ADMIN_TOKEN (X-Admin-Token header); refused in production without it."""
    _admin(request)
    p = _profile(pid)
    decision = str(body.get("decision") or "").lower()
    if decision not in ("approve", "reject"):
        raise HTTPException(422, "decision must be approve or reject")
    now = datetime.now(IST).isoformat(timespec="seconds")
    p["verification_status"] = "approved" if decision == "approve" else "rejected"
    p["onboarding_status"] = "approved" if decision == "approve" else "needs_changes"
    p["verification_reviewed_at"] = now
    p["verification_notes"] = str(body.get("notes") or ("Documents approved by reviewer." if decision == "approve" else "Documents need correction or replacement."))[:500]
    for doc in p.get("documents") or []:
        if isinstance(doc, dict) and doc.get("review_status") == "pending":
            doc["review_status"] = "approved" if decision == "approve" else "rejected"
            doc["status"] = "valid" if decision == "approve" else "needs_changes"
    _save()
    return _profile_view(p)


@app.post("/api/assess")
def post_assess(body: dict):
    t = _tender(body.get("tender_id"))
    p = _profile(body.get("profile_id") or "p-northstar")
    if p.get("verification_status") != "approved":
        raise HTTPException(409, "MSME verification is required before evaluation. Submit complete profile details and legitimate documents for manual review (up to 12 hours).")
    return public(assess(t, p))


@app.get("/api/assessments")
def list_assessments():
    rows = sorted(ASSESSMENTS.values(), key=lambda a: (a["created_at"], a["id"]), reverse=True)
    return [{"id": a["id"], "created_at": a["created_at"], "tender_bid": a["tender"]["bid"],
             "tender_title": a["tender"]["title"], "profile_name": a["profile"]["name"], "kind": a["kind"],
             "verdict": a["verdict"], "coverage": a["coverage"], "rule_version": a["rule_version"]} for a in rows]


@app.get("/api/assessments/{aid}")
def get_assessment(aid: str):
    a = ASSESSMENTS.get(aid)
    if not a:
        raise HTTPException(404, f"assessment {aid} not found")
    return public(a)


@app.get("/api/matrix")
def matrix(tender_id: str = ""):
    if not tender_id:
        tender_id = next(iter(sorted(TENDERS, key=lambda k: TENDERS[k].get("closes") or "")), "")
    t = _tender(tender_id)
    validations, _, _ = pipeline.run_validation(t)
    rows = []
    for p in PROFILES.values():
        if p.get("verification_status") != "approved":
            rows.append({"profile_id": p["id"], "name": p["name"], "role": p["role"], "verdict": "manual_review",
                         "coverage": 0, "criteria": {}, "gaps": ["MSME verification pending before evaluation"]})
        else:
            r = rules.evaluate(t, p, validations)
            rows.append({"profile_id": p["id"], "name": p["name"], "role": p["role"], "verdict": r["verdict"],
                         "coverage": r["coverage"], "criteria": {c["key"]: c["status"] for c in r["criteria"]},
                         "gaps": [c["_gap"] for c in r["criteria"] if c.get("_gap")]})
    return {"tender": tender_summary(t), "rows": rows}






CHECK_JOBS = {}
NEW_READS_PER_HOUR = int(os.environ.get("NEW_READS_PER_HOUR", "30"))
CHECK_LIMIT = 20
CHECK_WORKERS = 4
NEW_READ_SECONDS = 23


def _check_one(job, doc_id, profile):
    row = {"doc_id": doc_id, "tender_id": f"g-{doc_id}", "status": "ok"}
    try:
        t = _ingest_doc(doc_id)
        a = assess(t, profile, kind="batch")
        row.update(bid=t["bid"], title=t["title"], assessment_id=a["id"], verdict=a["verdict"],
                   coverage=a["coverage"], gaps=[c["_gap"] for c in a["criteria"] if c.get("_gap")])
    except HTTPException as e:
        row.update(status="error", error=str(e.detail))
    except Exception as e:
        row.update(status="error", error=f"{type(e).__name__}: {e}"[:200])
    with _lock:
        job["results"].append(row)
        job["done"] += 1


def _run_check_job(job, doc_ids, profile):
    with ThreadPoolExecutor(max_workers=CHECK_WORKERS) as pool:
        for d in doc_ids:
            pool.submit(_check_one, job, d, profile)
    job["status"] = "done"
    job["finished_at"] = datetime.now(IST).isoformat(timespec="seconds")


def _job_view(job):
    groups = {"eligible": [], "eligible_relaxation": [], "manual_review": [], "not_eligible": [], "errors": []}
    for r in job["results"]:
        groups["errors" if r["status"] == "error" else r["verdict"]].append(r["doc_id"])
    return {k: v for k, v in job.items() if not k.startswith("_")} | {"groups": groups}


@app.post("/api/matches/check")
def start_check(body: dict, request: Request):
    """Run the eligibility check on chosen matched tenders (max 20 per click), in the background."""
    p = _profile(body.get("profile_id") or "p-northstar")
    if p.get("verification_status") != "approved":
        raise HTTPException(409, "MSME verification is required before evaluation. Submit complete profile details and legitimate documents for manual review (up to 12 hours).")
    ids = list(dict.fromkeys(str(d) for d in body.get("doc_ids") or [] if str(d).isdigit()))
    if not ids:
        raise HTTPException(422, "Choose at least one tender to check.")
    if len(ids) > CHECK_LIMIT:
        raise HTTPException(422, f"At most {CHECK_LIMIT} tenders per check.")
    new = [d for d in ids if f"g-{d}" not in TENDERS]
    if new:
        ratelimit.enforce(request, "check-all", 6, "Too many batch checks from this address; try again in an hour.")
    job = {"job_id": secrets.token_hex(4), "status": "running", "profile_id": p["id"], "total": len(ids), "done": 0,
           "new_reads": len(new), "est_seconds": round(len(new) / CHECK_WORKERS * NEW_READ_SECONDS) + len(ids),
           "est_cost_usd": 0 if not new else None,
           "started_at": datetime.now(IST).isoformat(timespec="seconds"), "results": []}
    CHECK_JOBS[job["job_id"]] = job
    threading.Thread(target=_run_check_job, args=(job, ids, p), daemon=True).start()
    return {k: job[k] for k in ("job_id", "total", "new_reads", "est_seconds", "est_cost_usd")}


@app.get("/api/matches/check/{job_id}")
def check_status(job_id: str):
    job = CHECK_JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "check not found (it may have run on another server instance)")
    return _job_view(job)


for _name in ("monitor", "portals", "matching", "assistant"):
    try:
        app.include_router(importlib.import_module(f"backend.{_name}").router)
    except (ImportError, AttributeError):
        pass


@app.get("/api/integrations")
def integrations():
    """What powers search, fetch and monitoring in this deployment, for the UI and operators."""
    web = webapi_client.health()
    return {"web_api": web,
            "search": {"used_for": ["discovery of tenders", "per-bid update check: other listings, corrigenda, extensions",
                                    "supplier matching"], "providers": web.get("search_providers") or [],
                       "index": web.get("index")},
            "fetch": {"used_for": ["CPPP, Central eTenders and state GePNIC portals (JSON feed, page fallback)"],
                      "browser": bool(web.get("browser")), "module": _loaded("portals")},
            "monitor": {"used_for": ["daily corrigendum / extension watch on saved bids, plus GeM's own closing date"],
                        "module": _loaded("monitor")},
            "signals_module": _signals_module() is not None}


@app.api_route("/api/cron/web-monitors", methods=["GET", "POST"])
def cron_web_monitors(request: Request):
    """Refresh the search index and run due Bid watch monitors when the Web API runs in-process (WEBAPI_URL unset). Call from a scheduler with
    Authorization: Bearer <CRON_SECRET>. A separately deployed Web API runs its own schedule instead."""
    secret = os.environ.get("CRON_SECRET", "").strip()
    if not secret or not hmac.compare_digest(request.headers.get("authorization") or "", f"Bearer {secret}"):
        raise HTTPException(401, "cron secret required")
    if webapi_client.mode() == "remote":
        return {"skipped": "the Web API is deployed separately and runs its own schedule"}
    from webapi import crawler, monitors as web_monitors
    crawled = crawler.tick(budget_s=30)
    return dict(web_monitors.tick(), crawled=crawled)


def _loaded(name):
    try:
        importlib.import_module(f"backend.{name}")
        return True
    except ImportError:
        return False





if (ROOT / "frontend").is_dir():
    app.mount("/", StaticFiles(directory=str(ROOT / "frontend"), html=True), name="frontend")
