"""One alert per event and rule, loud failure, exit code."""
import json

from conftest import FakeResp, FakeSession, feature

from seismograph import alert, cli, store


def a(eid="e1", rule="mag_above_p99"):
    return {"event_id": eid, "rule": rule, "value": 6.0, "threshold": 4.0, "n": 100}


def test_alert_once_per_event_and_rule(tmp_path):
    c = store.connect(tmp_path / "d.db")
    assert alert.record_alerts(c, [a()], session=None, webhook=None) == 1
    assert alert.record_alerts(c, [a()], session=None, webhook=None) == 0
    assert alert.record_alerts(c, [a(rule="other")], session=None, webhook=None) == 1
    row = c.execute("select event_id, rule, value, threshold, n from alerts limit 1").fetchone()
    assert tuple(row) == ("e1", "mag_above_p99", 6.0, 4.0, 100)


def test_webhook_off_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("SEISMOGRAPH_WEBHOOK_URL", raising=False)
    assert alert.webhook_url() is None
    c = store.connect(tmp_path / "d.db")
    s = FakeSession([])
    alert.record_alerts(c, [a()], session=s, webhook=alert.webhook_url())
    assert s.posts == []


def test_webhook_posts_json_when_set(tmp_path, monkeypatch):
    monkeypatch.setenv("SEISMOGRAPH_WEBHOOK_URL", "https://hook.test/x")
    c = store.connect(tmp_path / "d.db")
    s = FakeSession([])
    alert.record_alerts(c, [a()], session=s, webhook=alert.webhook_url())
    assert len(s.posts) == 1 and s.posts[0][0] == "https://hook.test/x"
    assert "e1" in json.dumps(s.posts[0][1]) and "text" in s.posts[0][1]
    alert.record_alerts(c, [a()], session=s, webhook=alert.webhook_url())
    assert len(s.posts) == 1  # rerun posts nothing


def test_failed_fetch_writes_failed_run_and_exits_nonzero(tmp_path, capsys):
    import requests
    db = tmp_path / "d.db"
    s = FakeSession([requests.ConnectionError("down")] * 20)
    code = cli.main(["run", "--db", str(db)], session=s, sleep=lambda x: None)
    assert code != 0
    row = store.connect(db).execute("select status, error from runs").fetchone()
    assert row[0] == "failed" and "down" in row[1]
    assert '"event": "run_failed"' in capsys.readouterr().out


def test_ok_run_counts_and_rerun_adds_no_alerts(tmp_path):
    db = tmp_path / "d.db"
    feats = [feature(f"e{i}", 1700000000000 + i * 1000, 1700000000000 + i * 1000, 1.0) for i in range(3)]
    def go():
        s = FakeSession([FakeResp(200, {"features": feats})])
        return cli.main(["run", "--db", str(db)], session=s, sleep=lambda x: None)
    assert go() == 0 and go() == 0
    rows = store.connect(db).execute("select status, fetched, new, updated, alerts from runs order by rowid").fetchall()
    assert [tuple(r) for r in rows] == [("ok", 3, 3, 0, 0), ("ok", 3, 0, 0, 0)]


def test_sockets_are_blocked():
    import socket
    import pytest
    with pytest.raises(AssertionError):
        socket.create_connection(("earthquake.usgs.gov", 443))


def test_only_new_events_are_evaluated(tmp_path):
    """An event stored in an earlier run is not judged against history that contains itself."""
    db = tmp_path / "d.db"
    feats = [feature(f"e{i}", 1700000000000 + i, 1700000000000 + i, 1.0) for i in range(99)]
    feats.append(feature("big", 1700000000500, 1700000000500, 6.0))
    for _ in range(2):
        s = FakeSession([FakeResp(200, {"features": feats})])
        assert cli.main(["run", "--db", str(db)], session=s, sleep=lambda x: None) == 0
    assert store.connect(db).execute("select count(*) from alerts where rule like 'mag%'").fetchone()[0] == 0
