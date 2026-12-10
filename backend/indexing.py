"""Tell the Web API's search index about tenders BidReady has just read at their source.

Runs in the background and never fails the caller: a search page must not slow down or break because of indexing.
Keys match webapi/crawler.py, so a bid seen by both stays one entry and a moved closing date is noticed.
"""

import logging
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from webapi import client

log = logging.getLogger("bidready")
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="indexing")


def gem_docs(bids):
    out = []
    for b in bids:
        if not b.get("bid"):
            continue
        where = ", ".join(x for x in (b.get("department"), b.get("ministry")) if x)
        out.append({"key": f"gem:{b['bid']}", "url": b["url"], "title": b.get("items") or b["bid"], "ref": b["bid"],
                    "kind": "tender", "closes": b.get("end"), "published": b.get("start"),
                    "text": ". ".join(x for x in (where, f"Quantity {b['quantity']}" if b.get("quantity") else "") if x)})
    return out


def portal_docs(key, base_url, tenders, corrigenda):
    out = []
    for kind, rows in (("tender", tenders), ("corrigendum", corrigenda)):
        for t in rows:
            title, ref = t.get("title") or "", t.get("reference") or ""
            if not (title or ref):
                continue
            ident = t.get("portal_id") or ref or title
            text = " ".join(x for x in ("Corrigendum" if kind == "corrigendum" else "", t.get("type") or "") if x)
            out.append({"key": f"{key}:{kind}:{ident}", "url": f"{base_url}?{kind}={urllib.parse.quote(str(ident), safe='')}",
                        "title": title or ref, "ref": ref, "kind": kind, "text": text, "closes": t.get("closing")})
    return out


def _send(docs):
    try:
        for i in range(0, len(docs), 200):
            client.add_documents(docs[i:i + 200])
    except Exception as e:
        log.warning("indexing failed: %s", e)


def remember(docs):
    if docs:
        _pool.submit(_send, docs)
