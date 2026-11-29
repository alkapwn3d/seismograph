"""As-of judging: every event and hour is judged once against what was stored before it."""
import random
import sqlite3
from datetime import datetime, timedelta, timezone

from conftest import FakeResp, FakeSession, feature

from seismograph import cli, store

NOW = datetime(2026, 11, 28, 18, 30, tzinfo=timezone.utc)


def ms(dt):
    return int(dt.timestamp() * 1000)


def go(db, feats, now=NOW, feed="all_week", session=None):
    s = session or FakeSession([FakeResp(200, {"features": feats})])
    assert cli.run_once(db, feed, s, lambda x: None, now=now) == 0
    return s


def week(seed=7, days=6, spike_hour=None):
    """Poisson-like hourly counts and heavy-tailed magnitudes over `days` days ending before NOW."""
    rng = random.Random(seed)
    cur = NOW.replace(minute=0)
    out, k = [], 0
    for h in range(2, days * 24):
        start = cur - timedelta(hours=h)
        n = rng.randint(1, 6) + (40 if h == spike_hour else 0)
        for i in range(n):
            t = start + timedelta(minutes=rng.randint(0, 59), seconds=i)
            out.append(feature(f"w{k}", ms(t), ms(t), round(1 + rng.expovariate(0.9), 1)))
            k += 1
    return out


def check_invariant(db):
    """Above its line iff an alert exists, for every judged hour and every judged event."""
    c = store.connect(db)
    hours = c.execute("select * from hours").fetchall()
    for h in hours:
        has = c.execute("select count(*) from alerts where event_id=? and rule='hour_count_high' and withdrawn is null",
                        (f"hour:{h['hour']}",)).fetchone()[0] == 1
        assert has == (h["fence"] is not None and h["count"] > h["fence"]), dict(h)
        start = datetime.fromisoformat(h["hour"])
        actual = c.execute("select count(*) from events where time >= ? and time < ?",
                           (start.isoformat(timespec="milliseconds"),
                            (start + timedelta(hours=1)).isoformat(timespec="milliseconds"))).fetchone()[0]
        assert actual == h["count"], dict(h)
    events = c.execute("select * from events where judged is not null").fetchall()
    for e in events:
        has = c.execute("select count(*) from alerts where event_id=? and rule='mag_above_p99' and withdrawn is null",
                        (e["id"],)).fetchone()[0] == 1
        assert has == (e["judged_thr"] is not None and e["mag"] > e["judged_thr"]), dict(e)
    return len(hours), c.execute("select count(*) from alerts where rule='hour_count_high' and withdrawn is null").fetchone()[0], \
        len(events), c.execute("select count(*) from alerts where rule='mag_above_p99' and withdrawn is null").fetchone()[0]


def test_invariant_after_history_load_and_later_runs(tmp_path):
    db = tmp_path / "d.db"
    feats = week(spike_hour=60)
    go(db, feats)
    nh, ha, ne, ma = check_invariant(db)
    c = store.connect(db)
    assert ne == c.execute("select count(*) from events").fetchone()[0] and nh >= 100
    assert ha >= 1 and ma >= 1  # the spike hour and the heavy tail are caught
    big = NOW - timedelta(minutes=5)
    go(db, feats + [feature("late", ms(big), ms(NOW), 9.0)], now=NOW + timedelta(minutes=40))
    check_invariant(db)
    assert c.execute("select count(*) from alerts where event_id='late'").fetchone()[0] == 1


def test_events_judged_against_strictly_earlier_only(tmp_path):
    db = tmp_path / "d.db"
    t0 = NOW - timedelta(hours=5)
    feats = [feature(f"e{i}", ms(t0 + timedelta(seconds=i)), ms(NOW), 2.0 + i / 1000) for i in range(100)]
    feats.append(feature("top", ms(t0 + timedelta(seconds=100)), ms(NOW), 8.0))
    go(db, feats)
    c = store.connect(db)
    top = c.execute("select * from events where id='top'").fetchone()
    first = c.execute("select * from events where id='e0'").fetchone()
    assert top["judged_n"] == 100 and top["judged_thr"] is not None and top["judged"]
    assert first["judged_thr"] is None and first["judged_n"] == 0  # under the minimum n: NULL


def test_catch_up_after_a_three_hour_gap_judges_all_three_hours(tmp_path):
    db = tmp_path / "d.db"
    feats = week()
    go(db, feats)
    c = store.connect(db)
    before = {r[0] for r in c.execute("select hour from hours")}
    later = NOW + timedelta(hours=3, minutes=5)  # 21:35, complete hours 18, 19, 20 are new
    go(db, feats, now=later, feed="all_day")
    new = {r[0] for r in c.execute("select hour from hours")} - before
    assert new == {f"2026-11-28T{h}:00:00+00:00" for h in (18, 19, 20)}
    check_invariant(db)


def test_late_count_change_rejudges_and_keeps_the_stored_fence(tmp_path):
    db = tmp_path / "d.db"
    feats = week()
    go(db, feats)
    c = store.connect(db)
    h = "2026-11-28T17:00:00+00:00"
    row = c.execute("select * from hours where hour=?", (h,)).fetchone()
    assert row["count"] == 0 and row["fence"] is not None
    late = [feature(f"l{i}", ms(NOW.replace(minute=0) - timedelta(hours=1) + timedelta(minutes=i)), ms(NOW), 1.0)
            for i in range(50)]
    go(db, feats + late, now=NOW + timedelta(minutes=5))
    after = c.execute("select * from hours where hour=?", (h,)).fetchone()
    assert after["count"] == 50 and after["fence"] == row["fence"] and after["judged"] != row["judged"]
    assert c.execute("select count(*) from alerts where event_id=?", (f"hour:{h}",)).fetchone()[0] == 1
    check_invariant(db)


def test_history_load_sends_nothing_but_later_alerts_do(tmp_path, monkeypatch):
    monkeypatch.setenv("SEISMOGRAPH_WEBHOOK_URL", "https://hook.test/x")
    db = tmp_path / "d.db"
    feats = week(spike_hour=60)
    s = go(db, feats)
    c = store.connect(db)
    assert c.execute("select count(*) from alerts").fetchone()[0] > 0 and s.posts == []
    s2 = FakeSession([FakeResp(200, {"features": feats + [feature("late", ms(NOW), ms(NOW), 9.0)]})])
    go(db, None, now=NOW + timedelta(minutes=5), session=s2)
    assert len(s2.posts) == 1 and "late" in s2.posts[0][1]["text"]


def test_old_schema_store_migrates_in_place(tmp_path):
    db = tmp_path / "old.db"
    raw = sqlite3.connect(db)
    raw.executescript("""
    create table events (id text primary key, time text, updated text, mag real, place text, lon real,
      lat real, depth_km real, url text);
    create table runs (id integer primary key, started text, finished text, status text, fetched integer,
      new integer, updated integer, alerts integer, error text);
    create table alerts (id integer primary key, created text, event_id text, rule text, value real,
      threshold real, n integer, unique (event_id, rule));""")
    t = NOW - timedelta(hours=3)
    raw.execute("insert into events values ('old1', ?, ?, 3.0, 'P', 1, 2, 3, 'u')",
                (t.isoformat(timespec="milliseconds"),) * 2)
    raw.commit()
    raw.close()
    go(db, [feature("new1", ms(NOW - timedelta(hours=1)), ms(NOW), 2.0)], feed="all_day")
    c = store.connect(db)
    assert c.execute("select judged from events where id='old1'").fetchone()[0] is not None
    assert c.execute("select count(*) from hours").fetchone()[0] >= 1
    assert c.execute("select attempts from runs order by id desc limit 1").fetchone()[0] == 1
    check_invariant(db)


def test_run_records_attempts_used(tmp_path):
    import requests
    db = tmp_path / "d.db"
    s = FakeSession([requests.ConnectionError("x"), FakeResp(200, {"features": []})])
    go(db, None, feed="all_day", session=s)
    assert store.connect(db).execute("select attempts from runs").fetchone()[0] == 2


def _real_store(tmp_path):
    """A store built at the real clock, because `check` reads the real clock."""
    global NOW
    saved, NOW = NOW, datetime.now(timezone.utc).replace(microsecond=0)
    try:
        db = tmp_path / "d.db"
        go(db, week(spike_hour=60), now=NOW)
    finally:
        NOW = saved
    return db


def test_check_passes_a_good_store_and_prints_counts(tmp_path, capsys):
    db = _real_store(tmp_path)
    capsys.readouterr()
    assert cli.main(["check", "--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("self-check passed:") and "judged hours" in out and "magnitude alerts" in out


def test_check_fails_on_a_planted_missed_hour_and_records_a_failed_run(tmp_path, capsys):
    db = _real_store(tmp_path)
    c = store.connect(db)
    h = c.execute("select hour from alerts a join hours h on a.event_id='hour:'||h.hour limit 1").fetchone()[0]
    c.execute("delete from alerts where event_id=?", (f"hour:{h}",))  # the alert for an hour above its line
    c.commit()
    assert cli.main(["check", "--db", str(db)]) == 1
    assert f"hour {h}" in capsys.readouterr().out
    assert c.execute("select status from runs order by id desc limit 1").fetchone()[0] == "failed"


def test_check_fails_on_an_unjudged_hour(tmp_path, capsys):
    db = _real_store(tmp_path)
    c = store.connect(db)
    c.execute("delete from hours where hour=(select max(hour) from hours)")
    c.commit()
    assert cli.main(["check", "--db", str(db)]) == 1
    assert "never judged" in capsys.readouterr().out


def test_migrated_store_with_old_unjudged_items_sends_no_messages(tmp_path, monkeypatch):
    """20 old large quakes found by the first judging run after migration are recorded, never posted."""
    monkeypatch.setenv("SEISMOGRAPH_WEBHOOK_URL", "https://hook.test/x")
    db = tmp_path / "old.db"
    raw = sqlite3.connect(db)
    raw.executescript("""
    create table events (id text primary key, time text, updated text, mag real, place text, lon real,
      lat real, depth_km real, url text);
    create table runs (id integer primary key, started text, finished text, status text, fetched integer,
      new integer, updated integer, alerts integer, error text);
    create table alerts (id integer primary key, created text, event_id text, rule text, value real,
      threshold real, n integer, unique (event_id, rule));""")
    rows = []
    for i in range(150):
        rows.append((f"s{i}", NOW - timedelta(hours=100, minutes=-i), 2.0 + (i % 10) / 10))
    for i in range(20):
        rows.append((f"b{i}", NOW - timedelta(hours=40 - i), 5.0 + i / 10))
    for eid, t, m in rows:
        stamp = t.isoformat(timespec="milliseconds")
        raw.execute("insert into events values (?,?,?,?,'P',1,2,3,'u')", (eid, stamp, stamp, m))
    raw.commit()
    raw.close()
    s = go(db, [feature("new1", ms(NOW - timedelta(hours=1)), ms(NOW), 2.0)], feed="all_day")
    c = store.connect(db)
    assert c.execute("select count(*) from alerts where rule='mag_above_p99' and withdrawn is null").fetchone()[0] >= 20
    assert s.posts == []


def test_a_hour_alert_is_withdrawn_not_deleted_when_the_count_falls_and_never_sent(tmp_path, monkeypatch):
    """Count now above the line iff an active alert exists; a withdrawn row keeps the new count and is not re-sent."""
    monkeypatch.setenv("SEISMOGRAPH_WEBHOOK_URL", "https://hook.test/x")
    db = tmp_path / "d.db"
    feats = week()
    go(db, feats)
    late = [feature(f"l{i}", ms(NOW.replace(minute=0) - timedelta(hours=1) + timedelta(minutes=i)), ms(NOW), 1.0)
            for i in range(50)]
    s = go(db, feats + late, now=NOW + timedelta(minutes=5))
    h = "hour:2026-11-28T17:00:00+00:00"
    assert len(s.posts) == 1  # the 50-quake hour was sent once
    c = store.connect(db)
    c.execute("delete from events where id like 'l%'")
    c.commit()
    s2 = go(db, feats, now=NOW + timedelta(minutes=10))
    row = c.execute("select * from alerts where event_id=?", (h,)).fetchone()
    assert row is not None and row["withdrawn"] is not None and row["withdrawn_value"] == 0 and s2.posts == []
    check_invariant(db)
    s3 = go(db, feats + late, now=NOW + timedelta(minutes=15))
    row = c.execute("select * from alerts where event_id=?", (h,)).fetchone()
    assert row["withdrawn"] is None and s3.posts == []  # active again, not sent a second time
    check_invariant(db)


def test_alerts_of_the_history_pass_carry_their_source(tmp_path):
    db = tmp_path / "d.db"
    feats = week(spike_hour=60)
    go(db, feats)
    c = store.connect(db)
    assert c.execute("select count(*) from alerts where source is null").fetchone()[0] == 0
    assert c.execute("select count(*) from alerts where source='history'").fetchone()[0] > 0
    go(db, feats + [feature("late", ms(NOW), ms(NOW), 9.0)], now=NOW + timedelta(minutes=5))
    assert c.execute("select source from alerts where event_id='late'").fetchone()[0] is None


def test_the_first_run_after_migration_is_a_history_pass(tmp_path):
    """An old-schema store: its first judging run flags every alert as history, whatever their age."""
    db = tmp_path / "old.db"
    raw = sqlite3.connect(db)
    raw.executescript("""
    create table events (id text primary key, time text, updated text, mag real, place text, lon real,
      lat real, depth_km real, url text);
    create table runs (id integer primary key, started text, finished text, status text, fetched integer,
      new integer, updated integer, alerts integer, error text);
    create table alerts (id integer primary key, created text, event_id text, rule text, value real,
      threshold real, n integer, unique (event_id, rule));""")
    for i in range(120):
        t = (NOW - timedelta(hours=60 - i // 3, minutes=-i % 3)).isoformat(timespec="milliseconds")
        raw.execute("insert into events values (?,?,?,?,'P',1,2,3,'u')", (f"s{i}", t, t, 2.0 + (i % 10) / 10))
    t = (NOW - timedelta(minutes=30)).isoformat(timespec="milliseconds")
    raw.execute("insert into events values ('fresh',?,?,9.0,'P',1,2,3,'u')", (t, t))
    raw.commit()
    raw.close()
    go(db, [feature("n", ms(NOW - timedelta(hours=1)), ms(NOW), 2.0)], feed="all_day")
    c = store.connect(db)
    assert c.execute("select source from alerts where event_id='fresh'").fetchone()[0] == "history"
