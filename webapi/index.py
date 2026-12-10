"""Our own tender search index: SQLite full-text search over tenders this system has seen at their source.

Documents come from webapi/crawler.py (portal feeds, GeM listings, permitted sites) and from BidReady itself, which
adds every GeM bid it looks up (POST /v1/index). No outside search engine is involved.

Each time a tender is seen again its closing date is compared with the stored one. A difference is recorded, so the
index can say "extended, was 20 Nov" from our own observations.
"""

import json
import re
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from . import store

SEED = Path(__file__).resolve().parent / "seed" / "index.jsonl"
MAX_TITLE, MAX_TEXT = 300, 600
KEEP_CLOSED_DAYS, KEEP_UNDATED_DAYS = 90, 180
KINDS = ("tender", "corrigendum", "page")
_seeded, _seed_lock = set(), threading.Lock()

_TRACKING = re.compile(r"^(utm_|fbclid|gclid|ref$|ref_|source$)")


def canonical_url(url):
    """Comparable form of a URL: no scheme difference, www., fragment, trailing slash or tracking parameters."""
    try:
        u = urlparse(url.strip())
    except ValueError:
        return url
    host = (u.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    q = urlencode(sorted((k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if not _TRACKING.match(k.lower())))
    return urlunparse(("", host, u.path.rstrip("/") or "/", "", q, ""))


def site_name(url):
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _clean(v, limit):
    return re.sub(r"\s+", " ", str(v or "")).strip()[:limit]


def _iso(v):
    m = re.match(r"\d{4}-\d{2}-\d{2}", str(v or ""))
    try:
        return date.fromisoformat(m.group(0)).isoformat() if m else None
    except ValueError:
        return None


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- writing

def _prepare(d):
    if not isinstance(d, dict):
        return None
    url, title = _clean(d.get("url"), 1000), _clean(d.get("title"), MAX_TITLE)
    if not title or urlparse(url).scheme not in ("http", "https") or not urlparse(url).hostname:
        return None
    kind = d.get("kind") if d.get("kind") in KINDS else "page"
    return {"key": _clean(d.get("key"), 400) or canonical_url(url), "url": url, "title": title,
            "text": _clean(d.get("text"), MAX_TEXT), "ref": _clean(d.get("ref"), 200), "kind": kind,
            "site": site_name(url), "closes": _iso(d.get("closes")), "published": _iso(d.get("published"))}


def add(docs, only_new=False):
    """Insert or refresh documents. only_new leaves known ones untouched (used by the seed: it may be older).
    -> {added, updated, moved, skipped}"""
    out = {"added": 0, "updated": 0, "moved": 0, "skipped": 0}
    ready = []
    for d in docs:
        p = _prepare(d)
        if p:
            ready.append(p)
        else:
            out["skipped"] += 1
    if not ready:
        return out
    now, q = _now(), store._q
    q("BEGIN IMMEDIATE")
    try:
        for d in ready:
            old = q("SELECT * FROM docs WHERE key=?", (d["key"],)).fetchone()
            if old and only_new:
                out["skipped"] += 1
                continue
            if old:
                if old["closes"] and d["closes"] and old["closes"] != d["closes"]:
                    q("INSERT INTO doc_changes (doc_id, seen_at, old, new) VALUES (?,?,?,?)",
                      (old["id"], now, old["closes"], d["closes"]))
                    out["moved"] += 1
                closes = d["closes"] or old["closes"]
                q("""UPDATE docs SET url=?, title=?, text=?, ref=?, kind=?, site=?, closes=?, published=?, last_seen=?
                     WHERE id=?""", (d["url"], d["title"], d["text"], d["ref"], d["kind"], d["site"], closes,
                                     d["published"] or old["published"], now, old["id"]))
                if (old["title"], old["text"], old["ref"]) != (d["title"], d["text"], d["ref"]):
                    q("DELETE FROM docs_fts WHERE rowid=?", (old["id"],))
                    q("INSERT INTO docs_fts (rowid, title, text, ref) VALUES (?,?,?,?)",
                      (old["id"], d["title"], d["text"], d["ref"]))
                out["updated"] += 1
            else:
                cur = q("""INSERT INTO docs (key, url, title, text, ref, kind, site, closes, published, first_seen, last_seen)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                        (d["key"], d["url"], d["title"], d["text"], d["ref"], d["kind"], d["site"], d["closes"],
                         d["published"], now, now))
                q("INSERT INTO docs_fts (rowid, title, text, ref) VALUES (?,?,?,?)",
                  (cur.lastrowid, d["title"], d["text"], d["ref"]))
                out["added"] += 1
        q("COMMIT")
    except BaseException:
        q("ROLLBACK")
        raise
    return out


def prune(today=None):
    """Forget tenders that closed long ago and undated pages not seen for months."""
    today = today or datetime.now(timezone.utc).date()
    closed = (today - timedelta(days=KEEP_CLOSED_DAYS)).isoformat()
    unseen = (today - timedelta(days=KEEP_UNDATED_DAYS)).isoformat()
    q = store._q
    q("BEGIN IMMEDIATE")
    try:
        ids = [r["id"] for r in q("SELECT id FROM docs WHERE closes<? OR (closes IS NULL AND last_seen<?)", (closed, unseen))]
        for i in ids:
            q("DELETE FROM docs_fts WHERE rowid=?", (i,))
            q("DELETE FROM doc_changes WHERE doc_id=?", (i,))
            q("DELETE FROM docs WHERE id=?", (i,))
        q("COMMIT")
    except BaseException:
        q("ROLLBACK")
        raise
    return len(ids)


def ensure_seeded():
    """Load the shipped starter set once per database, so a fresh install or a cold serverless start can answer."""
    p = store.path()
    if p in _seeded:
        return
    with _seed_lock:
        if p in _seeded:
            return
        try:
            lines = SEED.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        add([json.loads(x) for x in lines if x.strip()], only_new=True)
        _seeded.add(p)


def stats():
    ensure_seeded()
    r = store._q("SELECT COUNT(*) n, SUM(kind='tender') t, SUM(closes>=?) o, MAX(last_seen) m FROM docs", (_now()[:10],)).fetchone()
    sites = {x["site"]: x["n"] for x in store._q("SELECT site, COUNT(*) n FROM docs GROUP BY site ORDER BY n DESC LIMIT 30")}
    changes = store._q("SELECT COUNT(*) n FROM doc_changes").fetchone()["n"]
    return {"documents": r["n"], "tenders": r["t"] or 0, "open": r["o"] or 0, "closing_date_changes": changes,
            "last_seen": r["m"], "sites": sites}


# ---------------------------------------------------------------- searching

_TOKEN = re.compile(r"[^\W_]+", re.U)
# words every tender has: they never decide a match when the query has better ones
_GENERIC = {"tender", "tenders", "bid", "bids", "notice", "for", "of", "the", "and", "in", "a", "an", "to", "with", "on", "by"}


def _phrase(text):
    toks = _TOKEN.findall(text)
    return '"' + " ".join(toks) + '"' if toks else None


def plans(query):
    """The query as FTS5 expressions, strictest first. Quoted phrases and site: are always required; -word excludes;
    'a OR b' is a choice; other words must all match first, then any of them."""
    site = None
    m = re.search(r"\bsite:(\S+)", query, re.I)
    if m:
        site = m.group(1).lower().strip('"').removeprefix("www.")
        query = query.replace(m.group(0), " ")
    must, groups, exclude, joined = [], [], [], False
    for neg, quoted, word in re.findall(r'(?<!\S)(-?)(?:"([^"]*)"|([^\s"]+))', query):
        if word == "OR":
            joined = bool(groups)
            continue
        ph = _phrase(quoted or word)
        if not ph:
            continue
        if neg:
            exclude.append(ph)
        elif quoted:
            must.append(ph)
            joined = False
        elif joined:
            groups[-1].append(ph)
            joined = False
        else:
            groups.append([ph])
    specific = [g for g in groups if not all(w.strip('"').lower() in _GENERIC for w in g)]
    if specific or must:
        groups = specific
    exprs = []
    if groups:
        exprs.append(must + ["(" + " OR ".join(g) + ")" for g in groups])
        if len(groups) > 1:
            exprs.append(must + ["(" + " OR ".join(w for g in groups for w in g) + ")"])
    if must:
        exprs.append(must)
    nots = "".join(f" NOT {x}" for x in exclude)
    return ["(" + " AND ".join(e) + ")" + nots for e in exprs], site


def _day(iso):
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%b %Y')}"


def _result(row):
    closes, parts = row["closes"], []
    change = store._q("SELECT * FROM doc_changes WHERE doc_id=? ORDER BY id DESC LIMIT 1", (row["id"],)).fetchone()
    # the current date always comes first: readers take the date next to "deadline" as the closing date
    if closes and change and change["new"] == closes:
        verb = "extended" if change["new"] > change["old"] else "brought forward"
        parts.append(f"Submission deadline {_day(closes)} ({verb}; it was {_day(change['old'])}).")
    elif closes:
        parts.append(f"Submission deadline {_day(closes)}.")
    if row["ref"] and row["ref"].lower() not in row["title"].lower():
        parts.append(row["ref"] + ".")
    parts.append(row["text"])
    return {"title": row["title"], "url": row["url"], "snippet": " ".join(x for x in parts if x), "site_name": row["site"],
            "date": row["published"], "kind": row["kind"], "closes": closes, "last_seen": row["last_seen"]}


def query(text, limit=10):
    """-> results, best first: strict matches before loose ones, and open tenders before closed ones."""
    ensure_seeded()
    exprs, site = plans(text)
    today, out, seen = _now()[:10], [], set()
    for expr in exprs:
        sql = """SELECT d.* FROM docs_fts JOIN docs d ON d.id=docs_fts.rowid WHERE docs_fts MATCH ?"""
        args = [expr]
        if site:
            sql += " AND (d.site=? OR d.site LIKE ?)"
            args += [site, "%." + site]
        sql += " ORDER BY (d.closes IS NOT NULL AND d.closes<?), bm25(docs_fts, 5.0, 1.0, 3.0), d.id DESC LIMIT ?"
        for row in store._q(sql, (*args, today, limit * 2)).fetchall():
            if row["id"] not in seen:
                seen.add(row["id"])
                out.append(_result(row))
        if len(out) >= limit:
            break
    return [dict(r, position=i) for i, r in enumerate(out[:limit], 1)]
