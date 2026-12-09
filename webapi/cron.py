"""Five-field cron expressions (minute hour day-of-month month day-of-week), evaluated in UTC.

Supports *, lists (1,15), ranges (1-5), steps (*/15, 0-30/10) and day-of-week 0-7 (0 and 7 are Sunday).
As in classic cron, when both day fields are restricted a day matches if either matches.
"""

from datetime import datetime, timedelta, timezone

_RANGES = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]


class CronError(ValueError):
    pass


def _field(text, lo, hi):
    out = set()
    for part in text.split(","):
        step = 1
        if "/" in part:
            part, s = part.split("/", 1)
            if not s.isdigit() or int(s) < 1:
                raise CronError(f"bad step in '{text}'")
            step = int(s)
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            x, y = part.split("-", 1)
            if not (x.isdigit() and y.isdigit()):
                raise CronError(f"bad range in '{text}'")
            a, b = int(x), int(y)
        elif part.isdigit():
            a = b = int(part)
            if step > 1:
                b = hi
        else:
            raise CronError(f"bad value '{part}'")
        if a < lo or b > hi or a > b:
            raise CronError(f"'{text}' is outside {lo}-{hi}")
        out.update(range(a, b + 1, step))
    return out


def parse(expr):
    parts = (expr or "").split()
    if len(parts) != 5:
        raise CronError("a schedule needs five fields: minute hour day month weekday")
    f = [_field(p, lo, hi) for p, (lo, hi) in zip(parts, _RANGES)]
    if 7 in f[4]:
        f[4].add(0)
    return {"min": f[0], "hour": f[1], "dom": f[2], "mon": f[3], "dow": f[4],
            "dom_any": parts[2] == "*", "dow_any": parts[4] == "*"}


def _day_ok(c, d):
    dom, dow = d.day in c["dom"], (d.isoweekday() % 7) in c["dow"]
    if c["dom_any"] and c["dow_any"]:
        return True
    if c["dom_any"]:
        return dow
    if c["dow_any"]:
        return dom
    return dom or dow


def next_after(expr, after=None):
    """The first matching minute strictly after `after` (UTC)."""
    c = parse(expr)
    t = (after or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(second=0, microsecond=0) + timedelta(minutes=1)
    limit = t + timedelta(days=366 * 4)
    while t < limit:
        if t.month not in c["mon"] or not _day_ok(c, t):
            t = (t + timedelta(days=1)).replace(hour=0, minute=0)
            continue
        if t.hour not in c["hour"]:
            t = (t + timedelta(hours=1)).replace(minute=0)
            continue
        if t.minute in c["min"]:
            return t
        t += timedelta(minutes=1)
    raise CronError("this schedule never runs")


def min_interval_minutes(expr):
    """Smallest gap between two runs over the next few days, to refuse schedules that are too frequent."""
    t, gaps = datetime(2027, 1, 1, tzinfo=timezone.utc), []
    prev = next_after(expr, t)
    for _ in range(50):
        nxt = next_after(expr, prev)
        gaps.append((nxt - prev).total_seconds() / 60)
        prev = nxt
    return min(gaps)
