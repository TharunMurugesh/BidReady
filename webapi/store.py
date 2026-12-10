"""Durable state for monitors, runs, idempotency keys and usage: SQLite in WAL mode.

One file, no server, safe for many threads in one process. For several API instances, put the file on one shared
volume behind a single instance, or swap this module for Postgres: every query is plain SQL through `_q`.
"""

import json
import os
import sqlite3
import threading
from pathlib import Path

from . import config

_local = threading.local()
_init_lock = threading.Lock()
_ready = set()

SCHEMA = """
CREATE TABLE IF NOT EXISTS monitors (
  id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, type TEXT NOT NULL, purpose TEXT,
  config TEXT NOT NULL, schedule_cron TEXT NOT NULL, status TEXT NOT NULL, webhook_url TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, next_run_at TEXT, last_run_at TEXT, last_error TEXT,
  last_run_id TEXT, run_count INTEGER NOT NULL DEFAULT 0, idempotency_key TEXT
);
CREATE INDEX IF NOT EXISTS monitors_owner ON monitors(owner, status);
CREATE INDEX IF NOT EXISTS monitors_due ON monitors(status, next_run_at);
CREATE UNIQUE INDEX IF NOT EXISTS monitors_idem ON monitors(owner, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, monitor_id TEXT NOT NULL, created_at TEXT NOT NULL, trigger TEXT NOT NULL,
  status TEXT NOT NULL, duration_ms INTEGER, results TEXT, new_result_positions TEXT, changed_positions TEXT,
  change_detected INTEGER NOT NULL DEFAULT 0, snapshot TEXT, error TEXT
);
CREATE INDEX IF NOT EXISTS runs_monitor ON runs(monitor_id, created_at DESC);
CREATE TABLE IF NOT EXISTS usage (
  owner TEXT NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (owner, day, kind)
);
CREATE TABLE IF NOT EXISTS docs (
  id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, url TEXT NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL,
  ref TEXT NOT NULL, kind TEXT NOT NULL, site TEXT NOT NULL, closes TEXT, published TEXT,
  first_seen TEXT NOT NULL, last_seen TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS docs_site ON docs(site);
CREATE INDEX IF NOT EXISTS docs_closes ON docs(closes);
CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(title, text, ref, tokenize='porter unicode61');
CREATE TABLE IF NOT EXISTS doc_changes (
  id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL, seen_at TEXT NOT NULL, old TEXT NOT NULL, new TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS doc_changes_doc ON doc_changes(doc_id);
CREATE TABLE IF NOT EXISTS crawls (
  source TEXT PRIMARY KEY, next_at TEXT NOT NULL, last_at TEXT, duration_ms INTEGER, result TEXT, error TEXT
);
"""


def path():
    p = config.DB_PATH
    if os.environ.get("VERCEL") and not p.startswith("/tmp"):
        p = "/tmp/webapi.sqlite3"  # the deployment bundle is read-only; /tmp does not survive cold starts
    return p


def conn():
    p = path()
    c = getattr(_local, "conns", {}).get(p)
    if c is None:
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(p, timeout=15, isolation_level=None, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA foreign_keys=ON")
        with _init_lock:
            if p not in _ready:
                c.executescript(SCHEMA)
                _ready.add(p)
        if not hasattr(_local, "conns"):
            _local.conns = {}
        _local.conns[p] = c
    return c


def _q(sql, args=()):
    return conn().execute(sql, args)


def ok():
    try:
        _q("SELECT 1").fetchone()
        return True
    except sqlite3.Error:
        return False


# ---------------------------------------------------------------- monitors

def _monitor(row):
    if not row:
        return None
    m = dict(row)
    m["config"] = json.loads(m["config"] or "{}")
    m.pop("owner", None)
    return m


def insert_monitor(m, owner):
    _q("""INSERT INTO monitors (id, owner, name, type, purpose, config, schedule_cron, status, webhook_url, created_at,
          updated_at, next_run_at, idempotency_key) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
       (m["id"], owner, m["name"], m["type"], m.get("purpose"), json.dumps(m["config"]), m["schedule_cron"], m["status"],
        m.get("webhook_url"), m["created_at"], m["updated_at"], m.get("next_run_at"), m.get("idempotency_key")))


def get_monitor(mid, owner=None):
    if owner is None:
        return _monitor(_q("SELECT * FROM monitors WHERE id=?", (mid,)).fetchone())
    return _monitor(_q("SELECT * FROM monitors WHERE id=? AND owner=?", (mid, owner)).fetchone())


def owner_of(mid):
    r = _q("SELECT owner FROM monitors WHERE id=?", (mid,)).fetchone()
    return r["owner"] if r else None


def by_idempotency(owner, key):
    return _monitor(_q("SELECT * FROM monitors WHERE owner=? AND idempotency_key=?", (owner, key)).fetchone())


def list_monitors(owner, include_deleted=False):
    sql = "SELECT * FROM monitors WHERE owner=?" + ("" if include_deleted else " AND status!='deleted'") + " ORDER BY created_at"
    return [_monitor(r) for r in _q(sql, (owner,)).fetchall()]


def count_active(owner):
    return _q("SELECT COUNT(*) n FROM monitors WHERE owner=? AND status='active'", (owner,)).fetchone()["n"]


def update_monitor(mid, **fields):
    if "config" in fields:
        fields["config"] = json.dumps(fields["config"])
    cols = ", ".join(f"{k}=?" for k in fields)
    _q(f"UPDATE monitors SET {cols} WHERE id=?", (*fields.values(), mid))


def claim_due(now_iso, limit=20):
    """Monitors due now. Each is claimed by moving next_run_at to NULL in the same statement it is checked in,
    so two schedulers never run the same monitor twice."""
    rows = _q("SELECT id, next_run_at FROM monitors WHERE status='active' AND next_run_at IS NOT NULL AND next_run_at<=? "
              "ORDER BY next_run_at LIMIT ?", (now_iso, limit)).fetchall()
    claimed = []
    for r in rows:
        cur = _q("UPDATE monitors SET next_run_at=NULL WHERE id=? AND next_run_at=?", (r["id"], r["next_run_at"]))
        if cur.rowcount == 1:
            claimed.append(r["id"])
    return claimed


# ---------------------------------------------------------------- runs

_JSON_RUN = ("results", "new_result_positions", "changed_positions", "snapshot")


def _run(row):
    if not row:
        return None
    r = dict(row)
    for k in _JSON_RUN:
        r[k] = json.loads(r[k]) if r.get(k) else ([] if k != "snapshot" else None)
    r["change_detected"] = bool(r["change_detected"])
    return r


def insert_run(r):
    _q("""INSERT INTO runs (id, monitor_id, created_at, trigger, status, duration_ms, results, new_result_positions,
          changed_positions, change_detected, snapshot, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
       (r["id"], r["monitor_id"], r["created_at"], r["trigger"], r["status"], r.get("duration_ms"),
        json.dumps(r.get("results") or []), json.dumps(r.get("new_result_positions") or []),
        json.dumps(r.get("changed_positions") or []), int(bool(r.get("change_detected"))),
        json.dumps(r.get("snapshot")) if r.get("snapshot") is not None else None, r.get("error")))


def get_run(rid):
    return _run(_q("SELECT * FROM runs WHERE id=?", (rid,)).fetchone())


def list_runs(mid, limit=20):
    return [_run(r) for r in _q("SELECT * FROM runs WHERE monitor_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?", (mid, limit)).fetchall()]


def last_ok_runs(mid, limit=10):
    return [_run(r) for r in _q("SELECT * FROM runs WHERE monitor_id=? AND status!='failed' ORDER BY created_at DESC, rowid DESC LIMIT ?",
                                (mid, limit)).fetchall()]


def prune_runs(mid, keep=60):
    _q("DELETE FROM runs WHERE monitor_id=? AND id NOT IN (SELECT id FROM runs WHERE monitor_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?)",
       (mid, mid, keep))


# ---------------------------------------------------------------- usage

def count(owner, day, kind, n=1):
    _q("INSERT INTO usage (owner, day, kind, count) VALUES (?,?,?,?) ON CONFLICT(owner, day, kind) DO UPDATE SET count=count+?",
       (owner, day, kind, n, n))


def usage(owner, since_day):
    rows = _q("SELECT day, kind, count FROM usage WHERE owner=? AND day>=? ORDER BY day", (owner, since_day)).fetchall()
    return [dict(r) for r in rows]
