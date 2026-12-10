"""Crawler: fills our own search index (webapi/index.py), politely.

Official sources are on by default: GeM's public bid listing and the GePNIC portal feeds. Any other site is read only
when its host name is in WEBAPI_CRAWL_SITES, through the sitemaps it publishes.

Rules it keeps: it names itself (BidReadyBot), obeys robots.txt (RFC 9309) including Crawl-delay and
Content-Signal: search=no, skips pages marked noindex, pauses between requests to one host, and stores only a title,
a short extract, the closing date and a link. It stops at a bot challenge; it never tries to get around one.

Run by the scheduler, by /v1/cron/tick, or by hand:  python -m webapi.crawler [source ...]
"""

import html
import http.client
import http.cookiejar
import json
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
import zlib
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse

from . import config, fetch, index, netguard, store

GEM = "https://bidplus.gem.gov.in"
GEPNIC = {"cppp": "https://eprocure.gov.in", "etenders": "https://etenders.gov.in",
          "maha": "https://mahatenders.gov.in", "tn": "https://tntenders.gov.in"}
FEED_PATH = "/nggepnic_home_service/home/get-home-page-active-tenders"
GEM_QUERIES_PER_RUN = 4


class CrawlError(Exception):
    pass


# ---------------------------------------------------------------- robots.txt

class Robots:
    """RFC 9309 rules for one host, for our bot. The longest matching rule wins; Allow wins a tie."""

    def __init__(self, text):
        groups, agents, rules = [], [], None
        self.sitemaps = []
        for line in (text or "").splitlines():
            k, sep, v = line.split("#", 1)[0].partition(":")
            k, v = k.strip().lower(), v.strip()
            if not sep:
                continue
            if k == "sitemap":
                self.sitemaps.append(v)
            elif k == "user-agent":
                if rules is not None:  # a rule ended the previous group
                    agents, rules = [], None
                agents.append(v.lower())
            elif agents and k in ("allow", "disallow", "crawl-delay", "content-signal"):
                if rules is None:
                    rules = []
                    groups.append((agents, rules))
                rules.append((k, v))
        me = config.BOT_NAME.lower()
        mine = [r for a, r in groups if me in a] or [r for a, r in groups if "*" in a]
        self.paths, self.delay, self.search = [], 0.0, True
        for k, v in (x for r in mine for x in r):
            if k == "crawl-delay":
                try:
                    self.delay = max(self.delay, float(v))
                except ValueError:
                    pass
            elif k == "content-signal":
                if re.search(r"\bsearch\s*=\s*no\b", v, re.I):
                    self.search = False
            elif v:
                self.paths.append((len(v), k == "allow", self._regex(v)))

    @staticmethod
    def _regex(path):
        end = path.endswith("$")
        body = ".*".join(re.escape(p) for p in re.sub(r"\*+", "*", path.rstrip("$") if end else path).split("*"))
        return re.compile(body + ("$" if end else ""))

    def allows(self, url):
        if not self.search:
            return False
        u = urlparse(url)
        target = (u.path or "/") + ("?" + u.query if u.query else "")
        hits = [(n, ok) for n, ok, rx in self.paths if rx.match(target)]
        return max(hits)[1] if hits else True


_robots, _last_hit, _lock = {}, {}, threading.Lock()


def robots(host):
    hit = _robots.get(host)
    if hit and hit[0] > time.time():
        return hit[1]
    try:
        _, status, _, raw = fetch.http_get(f"https://{host}/robots.txt", user_agent=config.BOT_USER_AGENT)
    except fetch.FetchError:
        status, raw = 599, b""
    if status >= 500 or status == 429:
        rules = Robots("User-agent: *\nDisallow: /")  # unreachable: assume nothing is allowed, ask again soon
        _robots[host] = (time.time() + 900, rules)
    else:
        rules = Robots(raw[:500_000].decode("utf-8", "replace") if status < 400 else "")
        _robots[host] = (time.time() + 86400, rules)
    return rules


def _wait(host, delay):
    """Keep requests to one host at least `delay` seconds apart."""
    with _lock:
        at = max(time.time(), _last_hit.get(host, 0) + delay)
        _last_hit[host] = at
    time.sleep(max(0, at - time.time()))


def get(url, **kw):
    """A robots-checked, paced request. -> (final_url, content_type, bytes); raises CrawlError."""
    host = urlparse(url).hostname or ""
    rules = robots(host)
    if not rules.allows(url):
        raise CrawlError(f"robots.txt of {host} does not allow {urlparse(url).path}")
    _wait(host, max(rules.delay, config.CRAWL_DELAY_S))
    try:
        final, status, ctype, raw = fetch.http_get(url, user_agent=config.BOT_USER_AGENT, **kw)
    except fetch.FetchError as e:
        raise CrawlError(str(e)) from e
    if status >= 400:
        raise CrawlError(f"HTTP {status} from {host}")
    end = urlparse(final).hostname or ""
    if index.site_name(final) != index.site_name(url) or not robots(end).allows(final):
        raise CrawlError(f"{host} redirected to a page we may not read")
    return final, ctype, raw


# ---------------------------------------------------------------- official sources

_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def _portal_date(v):
    m = re.match(r"\s*(\d{1,2})-([A-Za-z]{3})[a-z]*-(\d{4})", v or "")
    try:
        return date(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1))).isoformat() if m else None
    except (KeyError, ValueError):
        return None


def gepnic_docs(source, data):
    """The portal's home-page feed as index documents, or None when the payload is not that feed."""
    if not isinstance(data, dict) or not isinstance(data.get("latestTenders"), dict):
        return None
    base, out = GEPNIC[source] + "/nggepnic/", []
    for kind, rows, title_key in (
            ("tender", data["latestTenders"].get("latestTendersList") or [], "tenderTitle"),
            ("corrigendum", (data.get("latestCorregendum") or {}).get("latestCorregendumList") or [], "corrigendumTitle")):
        for t in rows:
            title, ref = (t.get(title_key) or "").strip(), (t.get("referenceNo") or "").strip()
            if not (title or ref):
                continue
            ident = t.get("id") or ref or title
            text = " ".join(x for x in ("Corrigendum" if kind == "corrigendum" else "", t.get("corrigendumType") or "") if x)
            out.append({"key": f"{source}:{kind}:{ident}", "url": f"{base}?{kind}={urllib.parse.quote(str(ident), safe='')}",
                        "title": title or ref, "ref": ref, "kind": kind, "text": text,
                        "closes": _portal_date(t.get("closingDate"))})
    return out


def crawl_gepnic(source):
    root = GEPNIC[source]
    _, _, raw = get(root + FEED_PATH, method="POST", body="1",
                    headers={"Referer": root + "/", "Accept": "application/json, text/plain, */*",
                             "Content-Type": "application/x-www-form-urlencoded"})
    try:
        docs = gepnic_docs(source, json.loads(raw))
    except ValueError:
        docs = None
    if docs is None:
        raise CrawlError("the portal's tender feed returned an unexpected payload")
    return docs


def gem_docs(rows):
    """GeM listing rows as index documents."""
    def first(v):
        return (v[0] if v else None) if isinstance(v, list) else v
    out = []
    for d in rows:
        doc_id, bid = str(first(d.get("b_id")) or d.get("id") or ""), first(d.get("b_bid_number"))
        if not bid or not doc_id.isdigit():
            continue
        where = ", ".join(x for x in (first(d.get("ba_official_details_deptName")),
                                      first(d.get("ba_official_details_minName"))) if x)
        qty = first(d.get("b_total_quantity"))
        out.append({"key": f"gem:{bid}", "url": f"{GEM}/showbidDocument/{doc_id}", "ref": bid, "kind": "tender",
                    "title": first(d.get("b_category_name")) or bid, "closes": first(d.get("final_end_date_sort")),
                    "published": first(d.get("final_start_date_sort")),
                    "text": ". ".join(x for x in (where, f"Quantity {qty}" if qty else "") if x)})
    return out


def crawl_gem():
    """Newest-closing GeM bids for a few of the configured keywords; the keywords rotate from run to run."""
    if not robots(urlparse(GEM).hostname).allows(GEM + "/all-bids-data"):
        raise CrawlError("robots.txt of GeM does not allow its listing")
    qs = config.CRAWL_GEM_QUERIES
    turn = int(time.time() // 3600) * GEM_QUERIES_PER_RUN
    picked = list(dict.fromkeys(qs[(turn + i) % len(qs)] for i in range(GEM_QUERIES_PER_RUN))) if qs else []
    netguard.check(GEM)
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    opener.addheaders = [("User-Agent", config.BOT_USER_AGENT), ("X-Requested-With", "XMLHttpRequest"),
                         ("Referer", GEM + "/all-bids")]
    host, docs = urlparse(GEM).hostname, []
    try:
        page = opener.open(GEM + "/all-bids", timeout=config.FETCH_TIMEOUT_S).read(5_000_000).decode("utf-8", "ignore")
        token = re.search(r"'csrf_bd_gem_nk':\s*'([0-9a-f]+)'", page)
        if not token:
            raise CrawlError("GeM did not return its listing page")
        for q in picked:
            _wait(host, config.CRAWL_DELAY_S)
            payload = {"param": {"searchBid": q, "searchType": "fullText"},
                       "filter": {"bidStatusType": "ongoing_bids", "byType": "all", "highBidValue": "",
                                  "byEndDate": {"from": "", "to": ""}, "sort": "Bid-End-Date-Latest"}}
            body = urllib.parse.urlencode({"payload": json.dumps(payload), "csrf_bd_gem_nk": token.group(1)}).encode()
            data = json.loads(opener.open(GEM + "/all-bids-data", data=body, timeout=config.FETCH_TIMEOUT_S).read(10_000_000))
            docs += gem_docs(((data.get("response") or {}).get("response") or {}).get("docs") or [])
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise CrawlError(f"GeM listing failed: {type(e).__name__}") from e
    return docs


# ---------------------------------------------------------------- other sites, by sitemap

def sitemap(raw):
    """-> (page entries, child sitemaps), each [(url, lastmod)]. Read with patterns, so no XML entity is ever expanded."""
    if raw[:2] == b"\x1f\x8b":
        raw = zlib.decompressobj(31).decompress(raw, 50_000_000)
    text = raw.decode("utf-8", "replace")
    out = {"url": [], "sitemap": []}
    for tag, body in re.findall(r"<(url|sitemap)>(.*?)</\1>", text, re.S):
        loc = re.search(r"<loc>\s*(.*?)\s*</loc>", body, re.S)
        mod = re.search(r"<lastmod>\s*([\d-]{10})", body)
        if loc:
            out[tag].append((html.unescape(loc.group(1)), mod.group(1) if mod else ""))
    return out["url"], out["sitemap"]


_CLOSING = re.compile(r"(?:deadline|closing|closes|last date|due date|submission|end date)[^.<]{0,40}?"
                      r"(\d{1,2})[\s-]+([A-Za-z]{3})[a-z]*[\s,-]+(\d{4})", re.I)
_BID = re.compile(r"GEM\s*/\s*\d{4}\s*/\s*[A-Z]\s*/\s*\d+", re.I)


def _attrs(tag):
    return {k.lower(): html.unescape(a or b) for k, a, b in re.findall(r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag)}


def page_doc(url, text):
    """One tender page as an index document, or None when it says noindex. Keeps the page's own description only."""
    meta = {}
    for tag in re.findall(r"<meta\b[^>]*>", text[:200_000], re.I):
        a = _attrs(tag)
        name = (a.get("name") or a.get("property") or "").lower()
        if name and name not in meta:
            meta[name] = a.get("content") or ""
    if "noindex" in (meta.get("robots", "") + meta.get(config.BOT_NAME.lower(), "")).lower():
        return None
    m = re.search(r"<title[^>]*>(.*?)</title>", text[:200_000], re.I | re.S)
    title = re.sub(r"\s+", " ", html.unescape(m.group(1))).strip() if m else ""
    desc = meta.get("description") or meta.get("og:description") or ""
    if not title or re.match(r"just a moment|attention required|access denied", title, re.I):
        return None
    bid = _BID.search(title + " " + desc)
    c = _CLOSING.search(desc)
    return {"url": url, "title": title, "text": desc[:300], "kind": "page",
            "ref": re.sub(r"\s", "", bid.group(0)).upper() if bid else "",
            "closes": _portal_date("-".join(c.groups())) if c else None}


def crawl_site(host, stop_at):
    """New or changed pages of one permitted site, newest first. Yields one document at a time."""
    rules = robots(host)
    if not rules.allows(f"https://{host}/"):
        raise CrawlError(f"robots.txt of {host} does not allow crawling")
    queue, pages, seen = [(u, "") for u in rules.sitemaps or [f"https://{host}/sitemap.xml"]], [], set()
    while queue and len(seen) < 8 and len(pages) < 20_000 and time.time() < stop_at:
        url, _ = queue.pop(0)
        if url in seen or index.site_name(url) != index.site_name(f"https://{host}"):
            continue
        seen.add(url)
        found, children = sitemap(get(url)[2])
        pages += found
        queue += sorted(children, key=lambda x: x[1], reverse=True)
    pages.sort(key=lambda x: x[1], reverse=True)
    done = 0
    for url, mod in pages:
        if done >= config.CRAWL_PAGES_PER_RUN or time.time() >= stop_at:
            return
        if not rules.allows(url) or index.site_name(url) != index.site_name(f"https://{host}"):
            continue
        old = store._q("SELECT last_seen FROM docs WHERE key=?", (index.canonical_url(url),)).fetchone()
        if old and (not mod or old["last_seen"][:10] >= mod):
            continue
        done += 1
        try:
            final, ctype, raw = get(url)
        except CrawlError:
            continue
        doc = page_doc(url, fetch._decode(raw, ctype)) if "html" in ctype else None
        if doc:
            yield doc


# ---------------------------------------------------------------- running

def sources():
    """-> {name: minutes between runs}"""
    out = {}
    for s in config.CRAWL_SOURCES:
        if s == "gem" or s in GEPNIC:
            out[s] = 60
    out.update({h.lower(): 24 * 60 for h in config.CRAWL_SITES})
    return out


def run(source, budget_s=300):
    """Read one source into the index. -> {source, added, updated, moved, ms} or {source, error, ms}. Never raises."""
    t0 = time.time()
    total, error = {"added": 0, "updated": 0, "moved": 0, "skipped": 0}, None

    def keep(docs):
        for k, v in index.add(docs).items():
            total[k] += v
    try:
        index.ensure_seeded()
        if source == "gem":
            keep(crawl_gem())
        elif source in GEPNIC:
            keep(crawl_gepnic(source))
        else:
            for doc in crawl_site(source, t0 + budget_s):
                keep([doc])
    except (CrawlError, netguard.BlockedURL) as e:
        error = str(e)
    except Exception as e:
        error = type(e).__name__
    ms = int((time.time() - t0) * 1000)
    store._q("""INSERT INTO crawls (source, next_at, last_at, duration_ms, result, error) VALUES (?,?,?,?,?,?)
                ON CONFLICT(source) DO UPDATE SET next_at=excluded.next_at, last_at=excluded.last_at,
                duration_ms=excluded.duration_ms, result=excluded.result, error=excluded.error""",
             (source, _in(sources().get(source, 60)), index._now(), ms, json.dumps(total), error))
    return {"source": source, "ms": ms, **({"error": error} if error else {}), **total}


def _in(minutes):
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat(timespec="seconds")


def _claim(source):
    """True for exactly one caller when the source is due. Holds it for 15 minutes, in case this process dies."""
    store._q("INSERT OR IGNORE INTO crawls (source, next_at) VALUES (?, '')", (source,))
    return store._q("UPDATE crawls SET next_at=? WHERE source=? AND next_at<=?",
                    (_in(15), source, index._now())).rowcount == 1


def tick(budget_s=300):
    """Run every source that is due, within the time budget."""
    stop, out = time.time() + budget_s, []
    for s in sources():
        if time.time() >= stop:
            break
        if _claim(s):
            out.append(run(s, stop - time.time()))
    if out:
        index.prune()
    return out


def status():
    return [dict(r, result=json.loads(r["result"] or "null")) for r in store._q("SELECT * FROM crawls ORDER BY source")]


if __name__ == "__main__":
    for name in sys.argv[1:] or sources():
        print(json.dumps(run(name)))
    print(json.dumps(index.stats(), indent=1))
