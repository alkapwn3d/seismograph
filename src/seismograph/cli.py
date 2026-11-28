"""CLI: python -m seismograph run [--db PATH] [--feed NAME] | build-site --db PATH --out DIR. Structured JSON log lines on stdout."""
import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone

from . import alert, detect, fetch, store


def log(event, **kw):
    print(json.dumps({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      "event": event, **kw}, default=str), flush=True)


def _dt(s):
    return datetime.fromisoformat(s)


def pick_feed(c, feed, now):
    """'auto': the week feed when the newest stored event is older than the day feed's span
    (or the store is empty), else the day feed. Any other name is used as given."""
    if feed != "auto":
        return feed
    newest = store.newest_event_time(c)
    return "all_week" if newest is None or now - newest > fetch.FEED_SPANS["all_day"] else "all_day"


def run_once(db, feed, session, sleep, prune=False, now=None):
    """One poll. `now` (a datetime with a zone) is the clock; default is the real time."""
    if now is not None and now.tzinfo is None:
        raise ValueError("now needs a time zone")
    started = now or datetime.now(timezone.utc)

    def stamp():
        return (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")

    c = store.connect(db)
    feed = pick_feed(c, feed, started)
    log("run_start", feed=feed, db=str(db))
    try:
        events = fetch.fetch_feed(fetch.FEEDS[feed], session=session, sleep=sleep, log=log)
    except fetch.FetchError as e:
        store.record_run(c, started.isoformat(timespec="seconds"), stamp(), "failed", error=str(e))
        log("run_failed", error=str(e))
        return 1
    span = fetch.FEED_SPANS.get(feed)
    covers_from = (started - span) if span else None
    # History = rows stored before this run, snapshotted before the upsert.
    hist_mags = store.magnitudes(c)
    hist_times = [_dt(t) for t in store.event_times(c)]
    known = {r[0] for r in c.execute("select id from events")}
    new, upd = store.upsert_events(c, events)
    alerts = detect.detect_events([e for e in events if e["id"] not in known], hist_mags)
    # Judge the last complete UTC hour; its history is the hours strictly before it that a run saw.
    cur = started.replace(minute=0, second=0, microsecond=0)
    target = cur - timedelta(hours=1)
    hist_counts = []
    if hist_times:
        first = min(hist_times).replace(minute=0, second=0, microsecond=0)
        raw = detect.hourly_counts(hist_times, first, target)
        seen = store.covered_hours(c, first, len(raw), cur, [(covers_from, started)] if covers_from else ())
        hist_counts = [n for n, ok in zip(raw, seen) if ok]
    count = store.count_in_hour(c, target.isoformat(timespec="milliseconds"),
                                (target + timedelta(hours=1)).isoformat(timespec="milliseconds"))
    fence = detect.hour_fence(hist_counts)
    h = detect.detect_hour(hist_counts, count, target)
    if h:
        alerts.append(h)
    thr = detect.mag_threshold(hist_mags)
    log("thresholds", mag_p99=thr[0] if thr else None, mag_n=len(hist_mags),
        hour_n=len(hist_counts), hour_count=count, hour=target.isoformat())
    if prune:
        store.prune(c, started)
    added = alert.record_alerts(c, alerts, session, alert.webhook_url(), log=log)
    store.record_run(c, started.isoformat(timespec="seconds"), stamp(), "ok",
                     fetched=len(events), new=new, updated=upd, alerts=added,
                     covers_from=covers_from.isoformat(timespec="seconds") if covers_from else None,
                     hour=target.isoformat(), hour_fence=fence, hour_n=len(hist_counts))
    log("run_ok", fetched=len(events), new=new, updated=upd, alerts=added, stored=len(known) + new)
    return 0


def main(argv=None, session=None, sleep=time.sleep):
    p = argparse.ArgumentParser(prog="seismograph")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--db", default="seismograph.db")
    r.add_argument("--feed", default="auto", choices=["auto", *sorted(fetch.FEEDS)],
                   help="auto: the week feed after a gap longer than a day, else the day feed")
    r.add_argument("--prune", action="store_true", help="drop rows older than the 7-day feed window")
    b = sub.add_parser("build-site")
    b.add_argument("--db", default="seismograph.db")
    b.add_argument("--out", default="site")
    b.add_argument("--now", default=None, help="UTC ISO time to build for (default: now)")
    a = p.parse_args(argv)
    if a.cmd == "build-site":
        from . import site
        try:
            now = datetime.fromisoformat(a.now) if a.now else datetime.now(timezone.utc)
        except ValueError:
            p.error("--now is not an ISO time")
        if now.tzinfo is None:
            p.error("--now needs a time zone, e.g. 2026-11-28T18:30:00+00:00")
        path = site.build_site(a.db, a.out, now)
        log("site_built", path=str(path), bytes=path.stat().st_size)
        return 0
    return run_once(a.db, a.feed, session or fetch.make_session(), sleep, a.prune)


if __name__ == "__main__":
    sys.exit(main())
