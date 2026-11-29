"""Alert messages read as plain sentences; log numbers are short; a failed-run page labels its older ok run."""
from datetime import datetime, timedelta, timezone

import requests
from conftest import FakeSession
from test_page import FRESH, NOW as PAGE_NOW, event, mk, page

from seismograph import alert, cli, fetch, store

HOOK = "https://hook.test/secret-path"


def posted(tmp_path, a, events=()):
    c = store.connect(tmp_path / "d.db")
    store.upsert_events(c, list(events))
    s = FakeSession([])
    alert.record_alerts(c, [a], s, HOOK)
    return s.posts[0][1]["text"]


def test_large_quake_alert_is_a_plain_sentence(tmp_path):
    """Defect: 'seismograph: mag_above_p99 on us6000ue72: value 5.2 > threshold 5.1 (n=1941)'."""
    t = datetime(2026, 11, 28, 21, 3, 10, tzinfo=timezone.utc)
    ev = event("us6000ue72", t, mag=5.2, place="164 km NW of Tobelo, Indonesia")
    a = {"event_id": "us6000ue72", "rule": "mag_above_p99", "value": 5.2, "threshold": 5.1, "n": 1941}
    text = posted(tmp_path, a, [ev])
    assert text == ("Large quake: M 5.2, 164 km NW of Tobelo, Indonesia, at 21:03 UTC on 28 Nov. "
                    "Alert line: M 5.1, the top 1% of the 1,941 quakes stored before it. Event ID: us6000ue72.")
    assert "mag_above_p99" not in text and "http" not in text and "n=" not in text


def test_busy_hour_alert_is_a_plain_sentence(tmp_path):
    """Defect: 'seismograph: hour_count_high on hour:2026-11-28T18:00:00+00:00: value 28 > threshold 21.5 (n=162)'."""
    a = {"event_id": "hour:2026-11-28T18:00:00+00:00", "rule": "hour_count_high", "value": 28,
         "threshold": 21.5, "n": 162}
    text = posted(tmp_path, a)
    assert text == ("Busy hour: 28 quakes from 18:00 to 19:00 UTC on 28 Nov. "
                    "Alert line: 21.5 quakes an hour, set from the 162 hours before it.")
    assert "hour_count_high" not in text and "hour:2026" not in text


def test_failed_run_alert_is_a_plain_sentence(tmp_path, monkeypatch):
    """Defect: 'seismograph: run failed at 2026-11-29T01:47:42+00:00: gave up after 4 attempts: HTTP 503'."""
    monkeypatch.setenv("SEISMOGRAPH_WEBHOOK_URL", HOOK)
    s = FakeSession([requests.ConnectionError("feed down")] * 20)
    now = datetime(2026, 11, 29, 1, 47, 42, tzinfo=timezone.utc)
    assert cli.run_once(tmp_path / "d.db", "all_day", s, lambda x: None, now=now) == 1
    assert s.posts[0][1]["text"] == ("The run failed at 01:47 UTC on 29 Nov: gave up after 4 attempts: "
                                     "ConnectionError: feed down. The page still shows the last good data.")


def test_retry_log_rounds_sleep_to_two_decimals():
    """Defect: sleep_s logged as 2.4609839996611313."""
    lines = []
    s = FakeSession([requests.ConnectionError("x"), requests.ConnectionError("x"), requests.ConnectionError("x"),
                     requests.ConnectionError("x")])
    try:
        fetch.fetch_feed("https://feed.test/x", session=s, sleep=lambda d: None, rng=lambda: 0.123456,
                         log=lambda ev, **k: lines.append(k))
    except fetch.FetchError:
        pass
    assert [k["sleep_s"] for k in lines] == [1.25, 2.49, 4.99]


def test_failed_newest_run_labels_the_older_ok_run(tmp_path):
    """Defect: after a failed run the block says 'The last run, step by step.' while it shows an older ok run."""
    ev = [event("a", PAGE_NOW - timedelta(hours=2))]
    s = (PAGE_NOW - timedelta(minutes=5)).isoformat(timespec="seconds")
    bad = page(mk(tmp_path, "b"), ev, [FRESH, dict(started=s, finished=s, status="failed", error="gave up")])
    assert "The last ok run, step by step." in bad and "The last run, step by step." not in bad
    assert "gave up" in bad  # the failure line stays
    good = page(mk(tmp_path, "g"), ev, [FRESH])
    assert "The last run, step by step." in good and "last ok run" not in good
