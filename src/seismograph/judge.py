"""As-of judging. Each event is judged once against the stored magnitudes of strictly earlier events;
each complete covered hour against the counts of covered hours strictly before it. The judgment is
stored with its threshold, so the page and `check` read what was decided, never recompute it."""
import bisect
from datetime import datetime, timedelta

from . import detect, store

# Basis: the workflow schedule is hourly because the hour rule judges hourly buckets (one run per bucket).
SCHEDULE_INTERVAL = timedelta(hours=1)
# Basis: one missed run is tolerated; two intervals without an ok run is stale. The page's stale banner and
# the webhook both use this one number: an alert found later than this after its moment is recorded, not sent.
STALE_AFTER = 2 * SCHEDULE_INTERVAL

MAG_RULE, HOUR_RULE = "mag_above_p99", "hour_count_high"


def _sync(c, event_id, rule, alert, value, stamp):
    """Make the alerts row match the judgment. An alert is never deleted: one the judgment no longer
    supports is marked withdrawn with the new value; one the judgment supports again is active again."""
    if alert is None:
        c.execute("update alerts set withdrawn=?, withdrawn_value=? where event_id=? and rule=? and withdrawn is null",
                  (stamp, value, event_id, rule))
    else:
        c.execute("update alerts set value=?, threshold=?, n=?, withdrawn=null, withdrawn_value=null "
                  "where event_id=? and rule=?", (alert["value"], alert["threshold"], alert["n"], event_id, rule))


def judge_events(c, now):
    """Judge events never judged, or whose magnitude changed since. Returns the alert dicts to record."""
    stamp = now.isoformat(timespec="seconds")
    rows = c.execute("select id, time, mag, judged, judged_mag, judged_thr, judged_n from events order by time").fetchall()
    earlier, out, i = [], [], 0
    while i < len(rows):
        j = i
        while j < len(rows) and rows[j]["time"] == rows[i]["time"]:
            j += 1  # events with one timestamp are not "strictly earlier" than each other
        for r in rows[i:j]:
            if r["judged"] is not None and r["judged_mag"] == r["mag"]:
                continue
            if r["judged"] is None:
                th = detect.mag_threshold(earlier)
                thr, n = (th[0] if th else None), len(earlier)
            else:  # a revised magnitude keeps the line that judged the quake the first time
                thr, n = r["judged_thr"], r["judged_n"]
            hit = thr is not None and r["mag"] is not None and r["mag"] > thr
            c.execute("update events set judged=?, judged_mag=?, judged_thr=?, judged_n=? where id=?",
                      (stamp, r["mag"], thr, n, r["id"]))
            a = {"event_id": r["id"], "rule": MAG_RULE, "value": r["mag"], "threshold": thr, "n": n} if hit else None
            _sync(c, r["id"], MAG_RULE, a, r["mag"], stamp)
            if a:
                out.append(a)
        for r in rows[i:j]:
            if r["mag"] is not None:
                bisect.insort(earlier, r["mag"])
        i = j
    c.commit()
    return out


def hour_floor(dt):
    return dt.replace(minute=0, second=0, microsecond=0)


def hour_state(c, now, extra=()):
    """(first, counts, seen, cur): hourly counts and coverage from the first stored event's hour up to
    the current (partial) hour `cur`, exclusive. Empty lists on an empty store."""
    times = [datetime.fromisoformat(t) for t in store.event_times(c)]
    cur = hour_floor(now)
    if not times:
        return cur, [], [], cur
    first = hour_floor(min(times))
    counts = detect.hourly_counts(times, first, cur)
    seen = store.covered_hours(c, first, len(counts), cur, extra)
    return first, counts, seen, cur


def window_start(cur):
    """Catch-up reaches back at most the store's prune window (the chart's first hour)."""
    return cur - timedelta(days=store.HISTORY_DAYS) + timedelta(hours=1)


def judge_hours(c, now, extra=()):
    """Judge every complete covered hour in the window not yet judged; re-judge an hour whose count
    changed, keeping its stored fence. Returns the alert dicts to record."""
    first, counts, seen, cur = hour_state(c, now, extra)
    stamp = now.isoformat(timespec="seconds")
    lo = window_start(cur)
    stored = {r["hour"]: r for r in c.execute("select * from hours")}
    out, hist = [], []
    for i, count in enumerate(counts):
        h = first + timedelta(hours=i)
        key = h.isoformat()
        if h >= lo and seen[i]:
            row = stored.get(key)
            if row is None:
                fence, n = detect.hour_fence(hist), len(hist)
            elif row["count"] != count:
                fence, n = row["fence"], row["n"]
            else:
                fence = None
                n = -1
            if n >= 0:
                c.execute("insert or replace into hours (hour, count, fence, n, judged) values (?,?,?,?,?)",
                          (key, count, fence, n, stamp))
                hit = fence is not None and count > fence
                a = {"event_id": f"hour:{key}", "rule": HOUR_RULE, "value": count, "threshold": fence,
                     "n": n} if hit else None
                _sync(c, f"hour:{key}", HOUR_RULE, a, count, stamp)
                if a:
                    out.append(a)
        if seen[i]:
            hist.append(count)
    c.commit()
    return out


def check(c, now):
    """The invariant on the whole store. Returns (summary, problems): problems is one line per break."""
    problems = []
    hours = c.execute("select * from hours order by hour").fetchall()
    all_hour = {r["event_id"]: r for r in c.execute("select * from alerts where rule=?", (HOUR_RULE,))}
    hour_alerts = {k: r for k, r in all_hour.items() if r["withdrawn"] is None}  # the active ones
    for h in hours:
        above = h["fence"] is not None and h["count"] > h["fence"]
        has = f"hour:{h['hour']}" in hour_alerts
        if above and not has:
            problems.append(f"hour {h['hour']}: {h['count']} above line {h['fence']:.1f}, no alert")
        if has and not above:
            problems.append(f"hour {h['hour']}: alert but {h['count']} not above line {h['fence']}")
    judged_hours = {f"hour:{h['hour']}" for h in hours}
    for eid in sorted(set(all_hour) - judged_hours):
        problems.append(f"{eid}: hour alert for an hour that was never judged")
    first, counts, seen, cur = hour_state(c, now)
    lo = window_start(cur)
    have = {h["hour"] for h in hours}
    for i in range(len(counts)):
        t = first + timedelta(hours=i)
        if t >= lo and seen[i] and t.isoformat() not in have:
            problems.append(f"hour {t.isoformat()}: complete, covered, never judged")
    for h in hours:
        t = datetime.fromisoformat(h["hour"])
        k = (t - first) // timedelta(hours=1)
        if 0 <= k < len(counts) and counts[k] != h["count"]:
            problems.append(f"hour {h['hour']}: judged at {h['count']}, store holds {counts[k]}")
    mag_alerts = {r["event_id"] for r in c.execute("select event_id from alerts where rule=? and withdrawn is null",
                                                                (MAG_RULE,))}
    events = c.execute("select id, mag, judged, judged_mag, judged_thr from events").fetchall()
    for e in events:
        if e["judged"] is None or e["judged_mag"] != e["mag"]:
            problems.append(f"event {e['id']}: not judged at its current magnitude")
            continue
        above = e["judged_thr"] is not None and e["mag"] is not None and e["mag"] > e["judged_thr"]
        if above != (e["id"] in mag_alerts):
            problems.append(f"event {e['id']}: M {e['mag']} vs line {e['judged_thr']}, "
                            f"{'alert missing' if above else 'alert without cause'}")
    summary = {"hours": len(hours), "hour_alerts": len(hour_alerts), "events": len(events),
               "mag_alerts": sum(1 for e in events if e["id"] in mag_alerts)}
    return summary, problems


def alert_end(c, a):
    """The moment an alert is about: the event time, or the end of the hour. None if the event is gone."""
    if a["event_id"].startswith("hour:"):
        return datetime.fromisoformat(a["event_id"][5:]) + SCHEDULE_INTERVAL
    r = c.execute("select time from events where id=?", (a["event_id"],)).fetchone()
    return datetime.fromisoformat(r["time"].replace("Z", "+00:00")) if r else None
