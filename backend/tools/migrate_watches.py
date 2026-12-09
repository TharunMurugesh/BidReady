"""Move Bid watches made with TinyFish Monitors onto the BidReady Web API.

    python -m backend.tools.migrate_watches            # show what would move
    python -m backend.tools.migrate_watches --apply    # create the new monitors, keep the old run history

For each watch in backend/corpus/watches.json whose monitor the Web API does not know, a new daily search monitor is
created (one baseline search) and the record is re-pointed at it. The last TinyFish run is kept as history.
This does NOT delete the TinyFish monitor: TinyFish keeps billing it until you delete it there
(for example `tinyfish monitor delete <id>` or the TinyFish dashboard).
"""

import argparse
import json

from backend import monitor


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="create the monitors (default: dry run)")
    args = ap.parse_args()

    rows = monitor._load()
    remote = monitor._remote()
    if remote is None:
        raise SystemExit("The Web API is not reachable; nothing was changed.")
    known = {m.get("id") for m in remote}
    todo = [r for r in rows if r.get("monitor_id") not in known and r.get("status") != "cancelled"]
    if not todo:
        print("Nothing to migrate: every watch already has a Web API monitor.")
        return
    for r in todo:
        print(f"{r.get('bid')}: old monitor {r.get('monitor_id')}" + ("" if args.apply else "  (dry run)"))
        if not args.apply:
            continue
        body = {"type": "search", "schedule_cron": monitor.SCHEDULE, "name": f"{monitor.PREFIX}{r['bid']}"[:100],
                "purpose": f"Corrigendum, extension or cancellation of GeM bid {r['bid']}",
                "config": {"query": monitor.query_for(r["bid"]), "result_limit": monitor.RESULT_LIMIT}}
        resp = monitor._call("POST", "/v1/monitors", body, idempotency_key=f"watch:{r['bid']}")
        new_id = (resp.get("monitor") or {}).get("id")
        if not new_id:
            print("  failed: no monitor id returned")
            continue
        r["previous_monitor"] = {"provider": "tinyfish", "id": r["monitor_id"], "last_run": r.get("last_run")}
        r["monitor_id"], r["schedule"], r["query"] = new_id, monitor.SCHEDULE, body["config"]["query"]
        r["last_run"] = monitor._run_record(resp.get("run"), r["bid"])
        print(f"  now {new_id}")
    if args.apply:
        monitor._save(rows)
        print(json.dumps({"migrated": len(todo)}))
        print("Remember to delete the old monitors at TinyFish; they are billed until you do.")


if __name__ == "__main__":
    main()
