"""Rebuild webapi/seed/index.jsonl, the starter set a new search index begins with.

Uses only what came from official sources: the stored GeM library, the saved GeM matches and the saved portal feeds.
Run: python -m backend.tools.build_index_seed
"""

import json
from datetime import date
from pathlib import Path

from backend import indexing, portals

ROOT = Path(__file__).resolve().parent.parent.parent
CORPUS = ROOT / "backend" / "corpus"


def main():
    docs = {}
    today = date.today().isoformat()
    bids = []
    for f in sorted((CORPUS / "matches_snapshot").glob("*.json")):
        for m in json.loads(f.read_text(encoding="utf-8")).get("matches", []):
            bids.append({"bid": m["bid"], "url": m["url"], "items": m["title"], "department": m.get("buyer"),
                         "ministry": m.get("ministry"), "quantity": m.get("quantity"), "end": m.get("closes_at") or m.get("closes")})
    for t in json.loads((CORPUS / "library.json").read_text(encoding="utf-8")):
        bids.append({"bid": t["bid"], "url": t["url"], "items": t["title"], "department": t.get("buyer"), "end": t.get("closes")})
    for d in indexing.gem_docs(bids):
        docs[d["key"]] = d
    for p in portals.PORTALS:
        f = CORPUS / "portals" / f"{p['key']}.json"
        if f.exists():
            c = json.loads(f.read_text(encoding="utf-8"))
            for d in indexing.portal_docs(p["key"], p["url"], c.get("tenders") or [], c.get("corrigenda") or []):
                if (d["closes"] or today) >= today:
                    docs[d["key"]] = d
    out = ROOT / "webapi" / "seed" / "index.jsonl"
    out.write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in docs.values()), encoding="utf-8")
    print(f"{len(docs)} documents -> {out}")


if __name__ == "__main__":
    main()
