"""Bid watch: a Web API search monitor watches the web for corrigenda, extensions or cancellations of a saved GeM
bid, and each check also asks GeM itself whether the bid's closing date has moved.

BidReady Web API monitors (webapi/, called through webapi.client; in-process unless WEBAPI_URL is set):
  POST   /v1/monitors              create + baseline run   -> {monitor, run}
  GET    /v1/monitors              list                    -> {monitors: [...]}       (each with last_run)
  GET    /v1/monitors/{id}         one monitor             -> monitor + last_run (scheduled runs included)
  POST   /v1/monitors/{id}/runs    run a check now         -> {run}
  DELETE /v1/monitors/{id}         delete                  -> {deleted, id}
The Web API stores every run, so scheduled checks show up here without BidReady having to be awake when they run.
Every public function returns a dict and never raises; failures come back as {"error": ...}.
"""

from . import config

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from webapi import client as webapi_client

from . import ratelimit, sources


WATCHES = Path(__file__).resolve().parent / "corpus" / "watches.json"
SCHEDULE = "30 0 * * *"  # 06:00 IST daily
RESULT_LIMIT = 10
CHANGE_WORDS = re.compile(r"corrigend|addend|amendment|extension|extended|extend|cancel|re-?tender|postpone", re.I)


class MonitorError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _now():
    return datetime.now(timezone.utc).isoformat()


def _call(method, path, body=None, timeout=60, idempotency_key=None):
    """One Web API monitors call. -> data dict; raises MonitorError. Tests replace this."""
    try:
        return webapi_client.monitors(method, path, body, idempotency_key=idempotency_key)
    except webapi_client.WebAPIError as e:
        raise MonitorError(str(e), e.status) from e




PREFIX = "BidReady · "
_MEM = {}


def _load():
    try:
        d = json.loads(WATCHES.read_text(encoding="utf-8"))
        rows = d if isinstance(d, list) else []
    except (OSError, ValueError):
        rows = []
    ids = {r.get("monitor_id") for r in rows}
    rows = [_MEM.get(r.get("monitor_id"), r) for r in rows]
    return rows + [r for i, r in _MEM.items() if i not in ids]


def _save(rows):
    _MEM.clear()
    _MEM.update({r["monitor_id"]: r for r in rows if r.get("monitor_id")})
    try:
        WATCHES.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _remote():
    """BidReady's monitors as the Web API lists them (the source of truth), or None when it can't be reached."""
    try:
        r = _call("GET", "/v1/monitors")
    except MonitorError:
        return None
    return [m for m in (r.get("monitors") or []) if (m.get("name") or "").startswith(PREFIX)]


def _from_monitor(m):
    """A record for a monitor that exists in the Web API but not in our file (made on another server instance)."""
    bid = (m.get("name") or "")[len(PREFIX):].strip()
    t = {}
    try:
        from backend import main
        t = next((x for x in main.TENDERS.values() if x.get("bid") == bid), {})
    except Exception:
        pass
    return {"monitor_id": m["id"], "bid": bid, "tender_id": t.get("id"), "title": t.get("title") or "",
            "buyer": t.get("buyer") or "", "closes": t.get("closes"),
            "query": (m.get("config") or {}).get("query") or query_for(bid),
            "schedule": m.get("schedule_cron") or SCHEDULE, "status": m.get("status") or "active",
            "created_at": m.get("created_at"), "last_error": m.get("last_error"), "last_run": None}


def _merge_last_run(rec, m):
    """Use the Web API's latest run (a scheduled one, say) when it is newer than the one we stored."""
    run = m.get("last_run")
    if run and run.get("id") != (rec.get("last_run") or {}).get("id") and \
            (run.get("created_at") or "") >= ((rec.get("last_run") or {}).get("at") or ""):
        rec["last_run"] = _run_record(run, rec.get("bid"))
    return rec


def _rows():
    """Watches = the Web API's list, with our stored last runs. Falls back to our copy when it is unreachable."""
    local = _load()
    remote = _remote()
    if remote is None:
        return local
    by_id = {r.get("monitor_id"): r for r in local}
    out = []
    for m in remote:
        rec = by_id.get(m.get("id")) or _from_monitor(m)
        rec["status"] = m.get("status") or rec.get("status")
        out.append(_merge_last_run(rec, m))
    return out


def _find(rows, monitor_id):
    return next((r for r in rows if r.get("monitor_id") == monitor_id), None)




def _bid_pattern(bid):
    """GEM/2026/B/8096659 also matches 'GEM-2026-B-8096659' and 'GEM 2026 B 8096659'."""
    parts = [re.escape(p) for p in re.split(r"[/\-\s]+", bid or "") if p]
    return re.compile(r"[/\-\s]*".join(parts), re.I) if parts else None




BOILERPLATE = re.compile(r"\w+\s*\(if any\)|[·•|�]\s*[\w -]{0,30}\s*(?=[·•|�])", re.I)


def detect_changes(results, bid):
    """Positions of results that name this exact bid AND use a corrigendum / extension / cancellation word."""
    pat = _bid_pattern(bid)
    if not pat:
        return []
    hits = []
    for r in results or []:
        text = " ".join(str(r.get(k) or "") for k in ("title", "snippet", "url"))
        if pat.search(text) and CHANGE_WORDS.search(BOILERPLATE.sub(" ", text)):
            hits.append(r.get("position"))
    return hits


def _run_record(run, bid):
    run = run or {}
    results = [{k: r.get(k) for k in ("position", "site_name", "title", "snippet", "url", "date") if r.get(k) is not None}
               for r in (run.get("results") or []) if isinstance(r, dict) and not r.get("error")]
    hits = detect_changes(results, bid)
    return {"id": run.get("id"), "at": run.get("created_at") or _now(), "status_code": run.get("status_code"),
            "result_count": len(results), "results": results,
            "new_result_positions": run.get("new_result_positions") or [],
            "change_positions": hits, "change_detected": bool(hits),
            "error": run.get("error")}


def _public(rec):
    out = dict(rec)
    last = rec.get("last_run") or {}
    out["change_detected"] = bool(last.get("change_detected"))
    out["last_run_at"] = last.get("at")
    return out




def query_for(bid):
    return f'"{bid}" corrigendum OR extension OR cancelled'


def gem_check(rec):
    """Ask GeM itself whether the bid is still listed and whether its closing date moved. GeM is the source of truth,
    so this is the strongest signal a watch can give. -> {checked_at, listed, end, original, moved} or {error}."""
    bid = rec.get("bid") or ""
    try:
        res = sources.search_gem_bids(bid, timeout=15)
    except sources.SourceError as e:
        return {"checked_at": _now(), "error": str(e)}
    hit = next((b for b in res.get("bids") or [] if (b.get("bid") or "").upper() == bid.upper()), None)
    original = (rec.get("closes") or "")[:10] or None
    if not hit:
        return {"checked_at": _now(), "listed": False, "end": None, "original": original, "moved": False}
    end = (hit.get("end") or "")[:10] or None
    return {"checked_at": _now(), "listed": True, "end": end, "original": original,
            "moved": bool(end and original and end != original)}


def create_watch(tender):
    """Start watching a tender (one baseline search now). Watching the same tender twice returns the first watch."""
    try:
        bid, tid = tender.get("bid"), tender.get("id")
        if not bid:
            return {"error": "tender has no bid number"}
        rows = _rows()
        existing = next((r for r in rows if (r.get("tender_id") == tid or r.get("bid") == bid)
                         and r.get("status") != "cancelled"), None)
        if existing:
            return dict(_public(existing), already_watching=True)
        body = {"type": "search", "schedule_cron": SCHEDULE, "name": f"{PREFIX}{bid}"[:100],
                "purpose": f"Corrigendum, extension or cancellation of GeM bid {bid}",
                "config": {"query": query_for(bid), "result_limit": RESULT_LIMIT}}
        resp = _call("POST", "/v1/monitors", body, idempotency_key=f"watch:{bid}")
        mon = resp.get("monitor") or {}
        if not mon.get("id"):
            return {"error": "the Web API did not return a monitor id"}
        rec = {"monitor_id": mon["id"], "bid": bid, "tender_id": tid, "title": tender.get("title") or "",
               "buyer": tender.get("buyer") or "", "closes": tender.get("closes"), "query": body["config"]["query"],
               "schedule": mon.get("schedule_cron") or SCHEDULE, "status": mon.get("status") or "active",
               "created_at": mon.get("created_at") or _now(), "last_error": mon.get("last_error"),
               "last_run": _run_record(resp.get("run"), bid)}
        rows.append(rec)
        _save(rows)
        return _public(rec)
    except MonitorError as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"create_watch failed: {e}"}


def list_watches():
    try:
        return {"watches": [_public(r) for r in _rows() if r.get("status") != "cancelled"]}
    except Exception as e:
        return {"error": f"list_watches failed: {e}"}


def get_watch(monitor_id):
    """Stored record (latest run results + change flag), refreshed with the monitor's live status and latest run."""
    try:
        rows = _rows()
        rec = _find(rows, monitor_id)
        if not rec:
            return {"error": f"no watch {monitor_id}"}
        try:
            mon = _call("GET", f"/v1/monitors/{monitor_id}")
            rec["status"] = mon.get("status") or rec.get("status")
            rec["last_error"] = mon.get("last_error")
            rec["schedule"] = mon.get("schedule_cron") or rec.get("schedule")
            _merge_last_run(rec, mon)
            _save(rows)
            out = _public(rec)
        except MonitorError as e:
            out = dict(_public(rec), live_error=str(e))
        return out
    except Exception as e:
        return {"error": f"get_watch failed: {e}"}


def run_watch(monitor_id):
    """Check now, outside the schedule: a fresh web search plus GeM's own listing of the bid."""
    try:
        rows = _rows()
        rec = _find(rows, monitor_id)
        if not rec:
            return {"error": f"no watch {monitor_id}"}
        resp = _call("POST", f"/v1/monitors/{monitor_id}/runs")
        rec["last_run"] = _run_record(resp.get("run"), rec.get("bid"))
        try:
            rec["gem"] = gem_check(rec)
        except Exception as e:  # the web result still counts when GeM cannot be asked
            rec["gem"] = {"checked_at": _now(), "error": f"{type(e).__name__}"}
        if rec["gem"].get("moved"):
            rec["last_run"]["change_detected"] = True
        _save(rows)
        return _public(rec)
    except MonitorError as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"run_watch failed: {e}"}


def cancel_watch(monitor_id):
    """Delete the Web API monitor and forget the watch."""
    try:
        rows = _rows()
        if not _find(rows, monitor_id):
            return {"error": f"no watch {monitor_id}"}
        try:
            _call("DELETE", f"/v1/monitors/{monitor_id}")
        except MonitorError as e:
            if e.status != 404 and "HTTP 404" not in str(e):
                return {"error": str(e)}
        _save([r for r in rows if r.get("monitor_id") != monitor_id])
        return {"deleted": True, "monitor_id": monitor_id}
    except Exception as e:
        return {"error": f"cancel_watch failed: {e}"}




router = APIRouter()


class WatchIn(BaseModel):
    tender_id: str


def _ok(res, missing_is_404=True):
    if "error" in res:
        code = 404 if missing_is_404 and res["error"].startswith("no watch") else 502
        raise HTTPException(code, res["error"])
    return res


@router.post("/api/watch")
def api_watch_create(body: WatchIn, request: Request):
    ratelimit.enforce(request, "watch-create", 20, "Too many new watches from this address; try again in an hour.")
    from backend import main
    t = main.TENDERS.get(body.tender_id)
    if not t:
        raise HTTPException(404, f"unknown tender {body.tender_id}")
    return _ok(create_watch(t))


@router.get("/api/watch")
def api_watch_list():
    return _ok(list_watches())


@router.get("/api/watch/{monitor_id}")
def api_watch_get(monitor_id: str):
    return _ok(get_watch(monitor_id))


@router.post("/api/watch/{monitor_id}/run")
def api_watch_run(monitor_id: str, request: Request):
    ratelimit.enforce(request, "watch-run", 30, "Too many checks from this address; try again in an hour.")
    return _ok(run_watch(monitor_id))


@router.delete("/api/watch/{monitor_id}")
def api_watch_cancel(monitor_id: str):
    return _ok(cancel_watch(monitor_id))
