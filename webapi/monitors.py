"""Monitors: re-run a search or re-read a page on a schedule and report what is new or changed.

Types
- search: config {query, result_limit}. A run lists the results; `new_result_positions` are results whose URL no
  earlier run returned, `changed_positions` are results seen before whose title or snippet now reads differently
  (an aggregator editing its listing is how a changed deadline usually shows up).
- page:   config {url, render?, wait_for?}. A run stores a fingerprint and the text; when the text changes the run
  reports `change_detected` with the lines added and removed.

The first run of a monitor (the baseline) never reports changes. Runs are stored, so clients can read history at
any time (GET /v1/monitors/{id}/runs), not only from the call that ran them.
"""

import difflib
import hashlib
import hmac
import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import httpx

from . import config, crawler, cron, fetch, netguard, search, store

TYPES = ("search", "page")
MIN_INTERVAL_MINUTES = 15
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="monitor")


class MonitorError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.status = code, status


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse_iso(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _next(expr):
    return cron.next_after(expr).isoformat(timespec="seconds").replace("+00:00", "Z")


def _validate(body):
    typ = body.get("type") or "search"
    if typ not in TYPES:
        raise MonitorError("bad_request", f"type must be one of {', '.join(TYPES)}")
    name = (body.get("name") or "").strip()[:200]
    if not name:
        raise MonitorError("bad_request", "name is required")
    cfg = dict(body.get("config") or {})
    if typ == "search":
        q = (cfg.get("query") or "").strip()
        if not q or len(q) > 400:
            raise MonitorError("bad_request", "config.query is required (at most 400 characters)")
        cfg = {"query": q, "result_limit": max(1, min(int(cfg.get("result_limit") or 10), 50))}
    else:
        try:
            netguard.check(cfg.get("url") or "")
        except netguard.BlockedURL as e:
            raise MonitorError("bad_request", f"config.url: {e}") from e
        cfg = {"url": cfg["url"], "render": cfg.get("render") or "auto", "wait_for": cfg.get("wait_for") or None}
    expr = (body.get("schedule_cron") or "0 3 * * *").strip()
    try:
        if cron.min_interval_minutes(expr) < MIN_INTERVAL_MINUTES:
            raise MonitorError("bad_request", f"schedules more frequent than every {MIN_INTERVAL_MINUTES} minutes are not allowed")
    except cron.CronError as e:
        raise MonitorError("bad_request", f"schedule_cron: {e}") from e
    hook = (body.get("webhook_url") or "").strip() or None
    if hook:
        try:
            netguard.check(hook)
        except netguard.BlockedURL as e:
            raise MonitorError("bad_request", f"webhook_url: {e}") from e
    return typ, name, cfg, expr, hook


# ---------------------------------------------------------------- run logic (pure parts are unit-tested)

def _fingerprint(r):
    return hashlib.sha1(((r.get("title") or "") + "\n" + (r.get("snippet") or "")).encode()).hexdigest()[:16]


def diff_search(results, history):
    """-> (new_positions, changed_positions) against earlier runs' results (newest first)."""
    seen = {}
    for run in reversed(history):  # oldest first, so the newest fingerprint per URL wins
        for r in run.get("results") or []:
            seen[search.canonical_url(r.get("url") or "")] = _fingerprint(r)
    new, changed = [], []
    for r in results:
        key = search.canonical_url(r.get("url") or "")
        if key not in seen:
            new.append(r["position"])
        elif seen[key] != _fingerprint(r):
            changed.append(r["position"])
    return new, changed


def diff_page(old_text, new_text, max_lines=40):
    a, b = (old_text or "").splitlines(), (new_text or "").splitlines()
    added, removed = [], []
    for line in difflib.unified_diff(a, b, lineterm="", n=0):
        if line.startswith("+") and not line.startswith("+++") and line[1:].strip():
            added.append(line[1:].strip())
        elif line.startswith("-") and not line.startswith("---") and line[1:].strip():
            removed.append(line[1:].strip())
    return {"added": added[:max_lines], "removed": removed[:max_lines],
            "added_count": len(added), "removed_count": len(removed)}


def execute(mid, trigger="schedule"):
    """Run one monitor now and store the run. -> run dict. Failures are stored as failed runs, never raised."""
    m = store.get_monitor(mid)
    if not m:
        raise MonitorError("not_found", f"no monitor {mid}", 404)
    history = store.last_ok_runs(mid, 10)
    run = {"id": "run_" + secrets.token_hex(8), "monitor_id": mid, "created_at": now_iso(), "trigger": trigger,
           "status": "success", "results": [], "new_result_positions": [], "changed_positions": [],
           "change_detected": False, "snapshot": None, "error": None}
    t0 = time.perf_counter()
    try:
        if m["type"] == "search":
            res = search.search(m["config"]["query"], limit=m["config"]["result_limit"])
            run["results"] = res["results"]
            if res["warnings"]:
                run["status"] = "partial"
            if history:
                run["new_result_positions"], run["changed_positions"] = diff_search(res["results"], history)
                run["change_detected"] = bool(run["new_result_positions"] or run["changed_positions"])
        else:
            page = fetch.fetch_one(m["config"]["url"], render=m["config"].get("render") or "auto",
                                   wait_for=m["config"].get("wait_for"), fresh=True)
            run["snapshot"] = {"sha256": page["sha256"], "title": page["title"], "chars": page["chars"],
                               "text": page["text"][:100_000]}
            prev = next((h for h in history if h.get("snapshot")), None)
            if prev and prev["snapshot"]["sha256"] != page["sha256"]:
                d = diff_page(prev["snapshot"].get("text"), page["text"])
                run["snapshot"]["diff"] = d
                run["change_detected"] = bool(d["added_count"] or d["removed_count"])
    except (search.SearchError, fetch.FetchError) as e:
        run["status"], run["error"] = "failed", str(e)
    except Exception as e:
        run["status"], run["error"] = "failed", f"internal error: {type(e).__name__}"
    run["duration_ms"] = int((time.perf_counter() - t0) * 1000)
    store.insert_run(run)
    store.prune_runs(mid)
    fields = {"last_run_at": run["created_at"], "last_run_id": run["id"], "last_error": run["error"],
              "run_count": (m.get("run_count") or 0) + 1, "updated_at": now_iso()}
    if m["status"] == "active":
        fields["next_run_at"] = _next(m["schedule_cron"])
    store.update_monitor(mid, **fields)
    if run["change_detected"] and m.get("webhook_url"):
        _pool.submit(_webhook, m, run)
    return run


def _webhook(m, run):
    body = json.dumps({"event": "monitor.change", "monitor": {"id": m["id"], "name": m["name"], "type": m["type"]},
                       "run": public_run(run)}, separators=(",", ":")).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "BidReadyWeb-Webhook/1.0"}
    if config.WEBHOOK_SECRET:
        ts = str(int(time.time()))
        sig = hmac.new(config.WEBHOOK_SECRET.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
        headers["X-Webhook-Timestamp"], headers["X-Webhook-Signature"] = ts, f"sha256={sig}"
    for attempt in range(3):
        try:
            netguard.check(m["webhook_url"])
            r = httpx.post(m["webhook_url"], content=body, headers=headers, timeout=10, follow_redirects=False)
            if r.status_code < 500:
                return
        except Exception:
            pass
        time.sleep(2 ** attempt)


def public_run(r):
    if not r:
        return None
    out = {k: v for k, v in r.items() if k != "monitor_id"}
    if out.get("snapshot") and "text" in out["snapshot"]:
        out["snapshot"] = {k: v for k, v in out["snapshot"].items() if k != "text"}
    out["status_code"] = 200 if r["status"] != "failed" else 502
    return out


def public_monitor(m, with_last_run=True):
    out = {k: v for k, v in m.items() if k not in ("idempotency_key", "last_run_id")}
    if with_last_run:
        out["last_run"] = public_run(store.get_run(m["last_run_id"])) if m.get("last_run_id") else None
    return out


# ---------------------------------------------------------------- operations used by the HTTP API and the client

def create(owner, body, idempotency_key=None):
    """-> ({monitor, run, existing}, created: bool). The baseline run happens now."""
    if idempotency_key:
        prev = store.by_idempotency(owner, idempotency_key)
        if prev:
            return {"monitor": public_monitor(prev, False), "run": public_run(store.get_run(prev.get("last_run_id"))),
                    "existing": True}, False
    typ, name, cfg, expr, hook = _validate(body)
    for m in store.list_monitors(owner):  # same name + config already active: return it instead of a duplicate
        if m["status"] == "active" and m["name"] == name and m["type"] == typ and m["config"] == cfg:
            return {"monitor": public_monitor(m, False), "run": public_run(store.get_run(m.get("last_run_id"))),
                    "existing": True}, False
    if store.count_active(owner) >= config.MAX_MONITORS_PER_KEY:
        raise MonitorError("limit_reached", f"at most {config.MAX_MONITORS_PER_KEY} active monitors per key", 429)
    ts = now_iso()
    m = {"id": "mon_" + secrets.token_hex(10), "name": name, "type": typ, "purpose": (body.get("purpose") or "")[:500] or None,
         "config": cfg, "schedule_cron": expr, "status": "active", "webhook_url": hook, "created_at": ts, "updated_at": ts,
         "next_run_at": _next(expr), "idempotency_key": idempotency_key}
    store.insert_monitor(m, owner)
    run = execute(m["id"], trigger="baseline")
    return {"monitor": public_monitor(store.get_monitor(m["id"]), False), "run": public_run(run), "existing": False}, True


def _owned(owner, mid):
    m = store.get_monitor(mid, owner)
    if not m or m["status"] == "deleted":
        raise MonitorError("not_found", f"no monitor {mid}", 404)
    return m


def get(owner, mid):
    return public_monitor(_owned(owner, mid))


def listing(owner):
    return {"monitors": [public_monitor(m) for m in store.list_monitors(owner)]}


def run_now(owner, mid):
    _owned(owner, mid)
    return {"run": public_run(execute(mid, trigger="manual"))}


def runs(owner, mid, limit=20):
    _owned(owner, mid)
    return {"runs": [public_run(r) for r in store.list_runs(mid, max(1, min(limit, 60)))]}


def update(owner, mid, body):
    m = _owned(owner, mid)
    fields = {"updated_at": now_iso()}
    if "status" in body:
        if body["status"] not in ("active", "paused"):
            raise MonitorError("bad_request", "status must be active or paused")
        fields["status"] = body["status"]
        fields["next_run_at"] = _next(body.get("schedule_cron") or m["schedule_cron"]) if body["status"] == "active" else None
    if body.get("schedule_cron"):
        merged = dict(m, **{k: body[k] for k in ("schedule_cron",)})
        _, _, _, expr, _ = _validate(dict(merged, config=m["config"]))
        fields["schedule_cron"] = expr
        if (fields.get("status") or m["status"]) == "active":
            fields["next_run_at"] = _next(expr)
    if "webhook_url" in body:
        hook = (body.get("webhook_url") or "").strip() or None
        if hook:
            try:
                netguard.check(hook)
            except netguard.BlockedURL as e:
                raise MonitorError("bad_request", f"webhook_url: {e}") from e
        fields["webhook_url"] = hook
    store.update_monitor(mid, **fields)
    return public_monitor(store.get_monitor(mid))


def delete(owner, mid):
    _owned(owner, mid)
    store.update_monitor(mid, status="deleted", next_run_at=None, updated_at=now_iso())
    return {"deleted": True, "id": mid}


def tick(limit=20):
    """Run every monitor that is due. Called by the background scheduler or an external cron."""
    ids = store.claim_due(now_iso(), limit)
    results = list(_pool.map(lambda i: execute(i, "schedule"), ids))
    return {"ran": len(ids), "changes": sum(1 for r in results if r["change_detected"]),
            "failed": sum(1 for r in results if r["status"] == "failed")}


_scheduler_started = False


def start_scheduler():
    """Background thread that calls tick() every WEBAPI_SCHEDULER_INTERVAL_S seconds (long-running deployments)."""
    global _scheduler_started
    if _scheduler_started:
        return
    _scheduler_started = True
    import threading

    def loop():
        while True:
            try:
                tick()
            except Exception:
                pass
            try:
                crawler.tick()
            except Exception:
                pass
            time.sleep(config.SCHEDULER_INTERVAL_S)

    threading.Thread(target=loop, name="monitor-scheduler", daemon=True).start()
