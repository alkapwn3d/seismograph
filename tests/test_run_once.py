"""End to end through run_once with an injected clock: alerts, the judged hour, bad feed bodies, restore."""
import json
import shutil
from datetime import datetime, timedelta, timezone

import pytest
import requests
from conftest import FakeResp, FakeSession, feature

from seismograph import alert, cli, fetch, store

NOW = datetime(2026, 11, 28, 18, 30, tzinfo=timezone.utc)
TARGET = "2026-11-28T17:00:00+00:00"  # the last complete hour at NOW


def ms(dt):
    return int(dt.timestamp() * 1000)


def go(db, feats, now=NOW, feed="all_week", session=None):
    s = session or FakeSession([FakeResp(200, {"features": feats})])
    assert cli.run_once(db, feed, s, lambda x: None, now=now) == 0
    return s


def history(n_hours=30, per_hour=2):
    """per_hour events in each of n_hours hours ending two hours before NOW; magnitudes rise slowly."""
    last = NOW.replace(minute=0) - timedelta(hours=2)
    out = []
    for h in range(n_hours):
        for k in range(per_hour):
            t = last - timedelta(hours=h) + timedelta(minutes=5 + k)
            out.append(feature(f"h{h}_{k}", ms(t), ms(t), 2.0 + 0.001 * (h * per_hour + k)))
    return out


def spike(hour_start, n=40):
    return [feature(f"s{i}", ms(hour_start + timedelta(minutes=i)), ms(NOW), 1.0) for i in range(n)]


def alerts(db, rule):
    return store.connect(db).execute("select * from alerts where rule=?", (rule,)).fetchall()


def last_run(db):
    return store.connect(db).execute("select * from runs order by id desc limit 1").fetchone()


def mag_base():
    recent = NOW - timedelta(hours=3)
    return [feature(f"b{i}", ms(recent + timedelta(minutes=i)), ms(recent), 2.0 + i / 100) for i in range(100)]


def test_run_once_raises_mag_alert(tmp_path):
    db = tmp_path / "d.db"
    base = mag_base()
    go(db, base)
    go(db, base + [feature("big", ms(NOW - timedelta(minutes=5)), ms(NOW), 9.0)])
    rows = alerts(db, "mag_above_p99")
    assert [r["event_id"] for r in rows] == ["big"] and rows[0]["n"] == 100 and rows[0]["value"] == 9.0
    assert last_run(db)["alerts"] == 1


def test_run_once_raises_hour_alert(tmp_path):
    db = tmp_path / "d.db"
    hist = history()
    go(db, hist)
    go(db, hist + spike(NOW.replace(minute=0) - timedelta(hours=1)))
    rows = alerts(db, "hour_count_high")
    assert [r["event_id"] for r in rows] == [f"hour:{TARGET}"]
    assert rows[0]["value"] == 40 and rows[0]["threshold"] < 40
    assert last_run(db)["hour"] == TARGET


def test_partial_hour_not_judged(tmp_path):
    """Events piled into the current, partial hour raise nothing; the run judges the hour before it."""
    db = tmp_path / "d.db"
    hist = history()
    go(db, hist)
    go(db, hist + spike(NOW.replace(minute=0)))
    assert alerts(db, "hour_count_high") == []
    assert last_run(db)["hour"] == TARGET


def test_judged_hour_not_in_own_history(tmp_path):
    """The hour a run judges is not part of the history its fence comes from."""
    db = tmp_path / "d.db"
    hist = history(n_hours=30)
    go(db, hist)
    go(db, hist + spike(NOW.replace(minute=0) - timedelta(hours=1)))
    first = NOW.replace(minute=0) - timedelta(hours=2 + 29)
    expected_n = int((datetime.fromisoformat(TARGET) - first) / timedelta(hours=1))  # hours strictly before
    assert last_run(db)["hour_n"] == expected_n
    assert alerts(db, "hour_count_high")[0]["n"] == expected_n


def test_week_feed_after_gap(tmp_path):
    """Newest stored event older than the day feed's span: the run asks for the week feed."""
    db = tmp_path / "d.db"
    old = NOW - timedelta(days=3)
    go(db, [feature("old", ms(old), ms(old), 2.0)])
    s = FakeSession([FakeResp(200, {"features": []})])
    assert cli.run_once(db, "auto", s, lambda x: None, now=NOW) == 0
    assert s.gets[0][0] == fetch.FEEDS["all_week"]
    fresh = NOW - timedelta(hours=2)
    go(db, [feature("new", ms(fresh), ms(fresh), 2.0)])
    s2 = FakeSession([FakeResp(200, {"features": []})])
    assert cli.run_once(db, "auto", s2, lambda x: None, now=NOW + timedelta(minutes=1)) == 0
    assert s2.gets[0][0] == fetch.FEEDS["all_day"]


def test_week_feed_on_empty_store(tmp_path):
    s = FakeSession([FakeResp(200, {"features": []})])
    assert cli.run_once(tmp_path / "d.db", "auto", s, lambda x: None, now=NOW) == 0
    assert s.gets[0][0] == fetch.FEEDS["all_week"]


def test_run_row_records_what_it_covered(tmp_path):
    db = tmp_path / "d.db"
    go(db, [], feed="all_day")
    assert datetime.fromisoformat(last_run(db)["covers_from"]) == NOW - fetch.FEED_SPANS["all_day"]


class BadBody(FakeResp):
    def json(self):
        raise ValueError("Expecting value: line 1 column 1 (char 0)")


def test_bad_json_records_failed_run(tmp_path):
    db = tmp_path / "d.db"
    s = FakeSession([BadBody(200)] * (fetch.MAX_RETRIES + 1))
    assert cli.run_once(db, "all_day", s, lambda x: None, now=NOW) == 1
    r = last_run(db)
    assert r["status"] == "failed" and "gave up" in r["error"]


def test_truncated_body_records_failed_run(tmp_path):
    db = tmp_path / "d.db"
    s = FakeSession([requests.exceptions.ChunkedEncodingError("cut")] * (fetch.MAX_RETRIES + 1))
    assert cli.run_once(db, "all_day", s, lambda x: None, now=NOW) == 1
    assert last_run(db)["status"] == "failed"


def test_feed_with_missing_fields_fails_loud(tmp_path):
    db = tmp_path / "d.db"
    s = FakeSession([FakeResp(200, {"features": [{"id": "x"}]})] * (fetch.MAX_RETRIES + 1))
    assert cli.run_once(db, "all_day", s, lambda x: None, now=NOW) == 1
    assert last_run(db)["status"] == "failed"


def test_webhook_error_logs_type_only(tmp_path):
    marker = "/hook/leakmarker"

    class Boom(FakeSession):
        def post(self, url, json=None, timeout=None):
            raise requests.ConnectionError(f"Max retries exceeded with url: {marker}")

    lines = []
    c = store.connect(tmp_path / "d.db")
    a = {"event_id": "e", "rule": "mag_above_p99", "value": 6.0, "threshold": 4.0, "n": 100}
    alert.record_alerts(c, [a], Boom([]), "https://hook.test" + marker, log=lambda ev, **k: lines.append((ev, k)))
    out = json.dumps(lines)
    assert "leakmarker" not in out and "ConnectionError" in out


def test_restore_no_refire_with_alert(tmp_path, monkeypatch):
    """Run 2 raises an alert; the state file is copied out and back; a run on the copy adds no alert or post."""
    monkeypatch.setenv("SEISMOGRAPH_WEBHOOK_URL", "https://hook.test/x")
    db1, db2 = tmp_path / "a.db", tmp_path / "state.db"
    base = mag_base()
    full = base + [feature("big", ms(NOW - timedelta(minutes=5)), ms(NOW), 9.0)]
    s = FakeSession([FakeResp(200, {"features": f}) for f in (base, full, full)])
    for _ in range(2):
        assert cli.run_once(db1, "all_day", s, lambda x: None, now=NOW) == 0
    assert len(alerts(db1, "mag_above_p99")) == 1 and len(s.posts) == 1
    shutil.copy(db1, db2)
    assert cli.run_once(db2, "all_day", s, lambda x: None, now=NOW + timedelta(minutes=1)) == 0
    assert len(alerts(db2, "mag_above_p99")) == 1 and len(s.posts) == 1
    assert store.connect(db2).execute("select count(*) from events").fetchone()[0] == 101


def test_now_without_zone_rejected(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["build-site", "--db", str(tmp_path / "d.db"), "--out", str(tmp_path / "o"),
                  "--now", "2026-11-28T18:30:00"])
    assert e.value.code != 0
    assert "zone" in capsys.readouterr().err
    with pytest.raises(ValueError):
        cli.run_once(tmp_path / "d.db", "all_day", FakeSession([]), lambda x: None, now=datetime(2026, 1, 1))


def test_alerts_pruned_with_their_hour_and_their_event(tmp_path):
    """Hour alerts go with their hour, quake alerts with their event (whole hours, not to the second)."""
    c = store.connect(tmp_path / "d.db")
    floor = (NOW - timedelta(days=7)).replace(minute=0)
    ev = lambda eid, t: c.execute("insert into events (id, time, updated, mag) values (?,?,?,2.0)",
                                  (eid, t.isoformat(timespec="milliseconds"),) * 1 + (t.isoformat(),))
    ev("gone", floor - timedelta(minutes=1))
    ev("kept", floor)
    ids = ["gone", "kept", f"hour:{(floor - timedelta(hours=1)).isoformat()}", f"hour:{floor.isoformat()}"]
    for eid in ids:
        c.execute("insert into alerts (created, event_id, rule, value, threshold, n) values (?,?,?,?,?,?)",
                  (NOW.isoformat(timespec="seconds"), eid, "mag_above_p99", 6.0, 4.0, 100))
    c.commit()
    store.prune(c, NOW)
    assert [r[0] for r in c.execute("select event_id from alerts order by id")] == [ids[1], ids[3]]


def test_hours_no_run_saw_stay_out_of_the_history(tmp_path):
    """Two day-feed runs three days apart: the hours between them are not zero counts in the fence history."""
    db = tmp_path / "d.db"
    early = NOW - timedelta(days=3)
    go(db, [feature("a", ms(early - timedelta(hours=1)), ms(early), 2.0)], now=early, feed="all_day")
    go(db, [feature("b", ms(NOW - timedelta(hours=1)), ms(NOW), 2.0)], now=NOW, feed="all_day")
    span_hours = int((NOW.replace(minute=0) - timedelta(hours=1) - (early - timedelta(hours=1)).replace(minute=0))
                     / timedelta(hours=1))
    n = last_run(db)["hour_n"]
    assert n <= 2 * 24 and n < span_hours
