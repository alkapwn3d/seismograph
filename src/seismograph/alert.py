"""Alerts: one row per (event, rule), a log line, an optional Slack-compatible webhook."""
import os
from datetime import datetime, timedelta, timezone

from . import fetch

# Basis: a webhook gets the same time limit as a feed request.
WEBHOOK_TIMEOUT_SECONDS = fetch.TIMEOUT_SECONDS


def _when(dt):
    return f"{dt:%H:%M} UTC on {dt.day} {dt:%b}"


def message(c, a):
    """One alert as a plain sentence. Every number is what the judge stored: value, line, n (quakes or hours judged against)."""
    if a["rule"] == "hour_count_high":
        start = datetime.fromisoformat(a["event_id"].removeprefix("hour:"))
        end = start + timedelta(hours=1)
        return (f"Busy hour: {int(a['value'])} quakes from {start:%H:%M} to {end:%H:%M} UTC on {start.day} {start:%b}. "
                f"Alert line: {a['threshold']:g} quakes an hour, set from the {a['n']:,} hours before it.")
    if a["rule"] == "mag_above_p99":
        ev = c.execute("select time, place from events where id=?", (a["event_id"],)).fetchone()
        where = (ev["place"] if ev and ev["place"] else "an unknown place")
        when = f", at {_when(datetime.fromisoformat(ev['time']))}" if ev else ""
        return (f"Large quake: M {a['value']:g}, {where}{when}. Alert line: M {a['threshold']:g}, "
                f"the top 1% of the {a['n']:,} quakes stored before it. Event ID: {a['event_id']}.")
    return f"{a['rule']} on {a['event_id']}: value {a['value']:g}, alert line {a['threshold']:g} (n={a['n']})"


def failed_message(started, error):
    return f"The run failed at {_when(started)}: {error}. The page still shows the last good data."


def webhook_url():
    return os.environ.get("SEISMOGRAPH_WEBHOOK_URL") or None


def record_alerts(c, alerts, session, webhook, log=lambda *a, **k: None, now=None, send=None, source=None):
    """Insert new alerts, return how many were new. A rerun adds 0. send(a) False: recorded, not posted."""
    added = 0
    for a in alerts:
        cur = c.execute("insert or ignore into alerts (created, event_id, rule, value, threshold, n, source) "
                        "values (?,?,?,?,?,?,?)",
                        ((now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
                         a["event_id"], a["rule"], a["value"], a["threshold"], a["n"], source))
        if cur.rowcount == 0:
            continue
        added += 1
        log("alert", **a)
        if webhook and send is not None and not send(a):
            log("alert_not_sent", event_id=a["event_id"], reason="found late")
        elif webhook:
            text = message(c, a)
            try:
                session.post(webhook, json={"text": text}, timeout=WEBHOOK_TIMEOUT_SECONDS)
            except Exception as e:  # the message can carry the URL path, which is the secret: log the type only
                log("webhook_failed", error=type(e).__name__, event_id=a["event_id"])
    c.commit()
    return added
