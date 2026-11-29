"""Alerts: one row per (event, rule), a log line, an optional Slack-compatible webhook."""
import os
from datetime import datetime, timezone

from . import fetch

# Basis: a webhook gets the same time limit as a feed request.
WEBHOOK_TIMEOUT_SECONDS = fetch.TIMEOUT_SECONDS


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
            text = (f"seismograph: {a['rule']} on {a['event_id']}: value {a['value']} "
                    f"> threshold {a['threshold']} (n={a['n']})")
            try:
                session.post(webhook, json={"text": text}, timeout=WEBHOOK_TIMEOUT_SECONDS)
            except Exception as e:  # the message can carry the URL path, which is the secret: log the type only
                log("webhook_failed", error=type(e).__name__, event_id=a["event_id"])
    c.commit()
    return added
