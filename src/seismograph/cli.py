"""CLI: python -m seismograph run [--db PATH] [--feed NAME] | check --db PATH | build-site --db PATH --out DIR | report --db PATH --out FILE. Structured JSON log lines on stdout."""
import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone

from . import alert, fetch, judge, store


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
    stats = {}
    try:
        events = fetch.fetch_feed(fetch.FEEDS[feed], session=session, sleep=sleep, log=log, stats=stats)
    except fetch.FetchError as e:
        store.record_run(c, started.isoformat(timespec="seconds"), stamp(), "failed", error=str(e),
                         attempts=stats.get("attempts"))
        log("run_failed", error=str(e))
        hook = alert.webhook_url()
        if hook:
            try:
                session.post(hook, json={"text": alert.failed_message(started, e)},
                             timeout=alert.WEBHOOK_TIMEOUT_SECONDS)
            except Exception as pe:  # the message can carry the URL path, which is the secret: log the type only
                log("alert_failed", error=type(pe).__name__)
        return 1
    span = fetch.FEED_SPANS.get(feed)
    covers_from = (started - span) if span else None
    # The history pass: nothing judged yet (an empty store, or the first run after the judging schema arrived).
    history = c.execute("select count(*) from events where judged is not null").fetchone()[0] == 0
    new, upd = store.upsert_events(c, events)
    alerts = judge.judge_events(c, started)
    alerts += judge.judge_hours(c, started, [(covers_from, started)] if covers_from else ())
    target = judge.hour_floor(started) - timedelta(hours=1)  # the last complete hour
    tj = c.execute("select fence, n from hours where hour=?", (target.isoformat(),)).fetchone()
    log("judged", events_alerts=sum(a["rule"] == judge.MAG_RULE for a in alerts),
        hour_alerts=sum(a["rule"] == judge.HOUR_RULE for a in alerts), hour=target.isoformat())
    if prune:
        store.prune(c, started)
    # A history pass is recorded and flagged with its source, never sent: those events are old news.
    def fresh(a):  # a late find is recorded and shown on the page, never sent
        end = judge.alert_end(c, a)
        return end is not None and started - end <= judge.STALE_AFTER

    added = alert.record_alerts(c, alerts, session, None if history else alert.webhook_url(), log=log,
                                now=started, send=fresh, source="history" if history else None)
    store.record_run(c, started.isoformat(timespec="seconds"), stamp(), "ok",
                     fetched=len(events), new=new, updated=upd, alerts=added,
                     covers_from=covers_from.isoformat(timespec="seconds") if covers_from else None,
                     hour=target.isoformat(), hour_fence=tj["fence"] if tj else None,
                     hour_n=tj["n"] if tj else None, attempts=stats.get("attempts"))
    log("run_ok", fetched=len(events), new=new, updated=upd, alerts=added, stored=c.execute("select count(*) from events").fetchone()[0])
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
    b.add_argument("--repo", default=None, help="code repository URL for the page's links (default: the page works it out)")
    b.add_argument("--now", default=None, help="UTC ISO time to build for (default: now)")
    k = sub.add_parser("check", help="self-check: the judging invariant on the whole store; exit 1 on a break")
    k.add_argument("--db", default="seismograph.db")
    q = sub.add_parser("report", help="write every stored event as CSV, newest first")
    q.add_argument("--db", default="seismograph.db")
    q.add_argument("--out", default="report.csv")
    a = p.parse_args(argv)
    if a.cmd == "report":
        n = store.write_report(store.connect(a.db), a.out)
        log("report_written", path=a.out, rows=n)
        return 0
    if a.cmd == "check":
        now = datetime.now(timezone.utc)
        c = store.connect(a.db)
        summary, problems = judge.check(c, now)
        for line in problems:
            print(f"self-check broken: {line}")
        if problems:
            t = now.isoformat(timespec="seconds")
            last = c.execute("select id from runs order by started desc, id desc limit 1").fetchone()
            err = f"self-check failed: {problems[0]}"
            if last:  # the latest run row becomes the failed one, so the strip and the record show it
                c.execute("update runs set status='failed', error=? where id=?", (err, last["id"]))
                c.commit()
            else:
                store.record_run(c, t, t, "failed", error=err)
            return 1
        print("self-check passed: {hours} judged hours, {hour_alerts} hour alerts, {events} judged events, "
              "{mag_alerts} magnitude alerts".format(**summary))
        return 0
    if a.cmd == "build-site":
        from . import site
        try:
            now = datetime.fromisoformat(a.now) if a.now else datetime.now(timezone.utc)
        except ValueError:
            p.error("--now is not an ISO time")
        if now.tzinfo is None:
            p.error("--now needs a time zone, e.g. 2026-11-28T18:30:00+00:00")
        path = site.build_site(a.db, a.out, now, repo=a.repo)
        log("site_built", path=str(path), bytes=path.stat().st_size, unknown_places=site.unknown_places(a.db))
        return 0
    return run_once(a.db, a.feed, session or fetch.make_session(), sleep, a.prune)


if __name__ == "__main__":
    sys.exit(main())
