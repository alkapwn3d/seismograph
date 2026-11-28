"""The built page: stats, chart, top 5, alerts, runs, last-updated time and the stale banner."""
import re
import shutil
from datetime import datetime, timedelta, timezone

from conftest import FakeResp, FakeSession, feature

from seismograph import cli, site, store

NOW = datetime(2026, 11, 28, 18, 30, tzinfo=timezone.utc)


def ms(dt):
    return int(dt.timestamp() * 1000)


def seed(path, n_hours=30, mags=None, now=NOW, ok_finished=None):
    """n_hours of one event per hour (hour -1 gets 6), a spike of mag, 2 alerts, 1 ok run."""
    c = store.connect(path)
    evs = []
    for h in range(1, n_hours + 1):
        t = now.replace(minute=15, second=0, microsecond=0) - timedelta(hours=h)
        for k in range(6 if h == 1 else 1):
            m = (mags or {}).get((h, k), 2.0 + 0.01 * h)
            evs.append({"id": f"e{h}_{k}", "time": t.isoformat(timespec="milliseconds"),
                        "updated": t.isoformat(timespec="milliseconds"), "mag": m,
                        "place": f"Place <{h}>", "lon": 1.0, "lat": 2.0, "depth_km": 3.0,
                        "url": f"https://earthquake.usgs.gov/earthquakes/eventpage/e{h}_{k}"})
    store.upsert_events(c, evs)
    fin = ok_finished or now - timedelta(minutes=10)
    covers = (now - timedelta(hours=n_hours + 1)).isoformat(timespec="seconds")
    store.record_run(c, fin.isoformat(timespec="seconds"), fin.isoformat(timespec="seconds"), "ok",
                     fetched=len(evs), new=len(evs), covers_from=covers, hour_fence=3.5, hour_n=29)
    c.execute("insert into alerts (created, event_id, rule, value, threshold, n) values (?,?,?,?,?,?)",
              (fin.isoformat(timespec="seconds"), "e3_0", "mag_above_p99", 6.5, 4.25, 120))
    c.commit()
    return c


def build(tmp_path, now=NOW, **kw):
    db = tmp_path / "d.db"
    seed(db, **kw)
    out = tmp_path / "site"
    site.build_site(db, out, now)
    return (out / "index.html").read_text()


def test_build_site_cli_writes_index(tmp_path):
    db = tmp_path / "d.db"
    seed(db)
    assert cli.main(["build-site", "--db", str(db), "--out", str(tmp_path / "o"),
                     "--now", NOW.isoformat()]) == 0
    html = (tmp_path / "o" / "index.html").read_text()
    assert "Data: U.S. Geological Survey" in html
    assert len(html) < 200_000


def test_page_has_top5_busiest_hour_alerts_runs_and_last_updated(tmp_path):
    html = build(tmp_path, mags={(5, 0): 7.1, (6, 0): 6.9, (7, 0): 6.8, (8, 0): 6.7, (9, 0): 6.6, (10, 0): 6.5})
    top = html.split('id="top5"')[1].split("</section>")[0]
    assert top.count("<li") == 5 and "7.1" in top and "6.6" in top and "6.5" not in top
    assert 'href="https://earthquake.usgs.gov/earthquakes/eventpage/e5_0"' in top
    assert "Place &lt;5&gt;" in top  # escaped
    assert "Busiest hour" in html and "6 events" in html
    al = html.split('id="alerts"')[1].split("</section>")[0]
    assert "mag_above_p99" in al and "6.5" in al and "4.25" in al and "n=120" in al
    assert 'id="runs"' in html and ">ok<" in html
    assert "2026-11-28 18:20 UTC" in html and "10 min ago" in html  # the zone is shown


def test_event_stored_by_two_runs_shows_once(tmp_path):
    """Two runs storing one id leave one row; the page lists it once."""
    c = store.connect(tmp_path / "d.db")
    t = NOW - timedelta(hours=2)
    f = [feature("dup", ms(t), ms(t), 8.8, place="Twice")]
    from seismograph import fetch
    for _ in range(2):
        store.upsert_events(c, fetch.parse({"features": f}))
    store.record_run(c, "2026-11-28T18:20:00+00:00", "2026-11-28T18:20:00+00:00", "ok")
    c.close()
    site.build_site(tmp_path / "d.db", tmp_path / "o", NOW)
    html = (tmp_path / "o" / "index.html").read_text()
    assert html.split('id="top5"')[1].split("</section>")[0].count("Twice") == 1


def test_chart_has_threshold_zero_hours_and_partial_marker(tmp_path):
    """Current hour marked partial; hours with 0 events draw as 0."""
    c = seed(tmp_path / "d.db", n_hours=30)
    c.execute("delete from events where id like 'e4_%'")  # an empty hour
    c.commit()
    c.close()
    site.build_site(tmp_path / "d.db", tmp_path / "o", NOW)
    html = (tmp_path / "o" / "index.html").read_text()
    assert "partial" in html and 'class="b partial"' in html
    assert "hour rule" in html  # threshold line label
    assert re.search(r'data-t="2026-11-28 14:00 UTC: 0 events"', html)
    assert re.search(r'<rect class="b" [^>]*height="0"', html)


def test_hour_series_matches_stored_counts(tmp_path):
    db = tmp_path / "d.db"
    c = seed(db, n_hours=30)
    counts, start = site.hourly_series(c, NOW)
    assert counts[-1] == 0 and counts[-2] == 6  # partial 18:00 hour has none; 17:00 has 6
    assert sum(counts) == c.execute("select count(*) from events").fetchone()[0]
    assert start.tzinfo is not None


def test_stale_banner_uses_last_ok_run_not_failed(tmp_path):
    """A fresh failed run does not hide that the last ok run is 3 h old."""
    db = tmp_path / "d.db"
    c = seed(db, ok_finished=NOW - timedelta(hours=3))
    store.record_run(c, NOW.isoformat(timespec="seconds"), NOW.isoformat(timespec="seconds"), "failed", error="x")
    c.close()
    site.build_site(db, tmp_path / "o", NOW)
    html = (tmp_path / "o" / "index.html").read_text()
    assert 'id="stale"' in html and 'id="stale" hidden' not in html
    assert "3 h" in html.split('id="stale"')[1][:400]


def test_fresh_page_has_hidden_banner_and_one_inline_script(tmp_path):
    html = build(tmp_path)
    assert 'id="stale" hidden' in html
    assert html.count("<script") == 1 and "<script src" not in html


def test_stale_threshold_is_two_intervals(tmp_path):
    assert site.STALE_AFTER == 2 * site.SCHEDULE_INTERVAL


def test_empty_store_says_no_data_yet(tmp_path):
    store.connect(tmp_path / "e.db").close()
    site.build_site(tmp_path / "e.db", tmp_path / "o", NOW)
    html = (tmp_path / "o" / "index.html").read_text()
    assert "no data yet" in html.lower()


def test_page_loads_nothing_from_another_host(tmp_path):
    html = build(tmp_path)
    assert not re.search(r"<link|@import|url\(|\ssrc=", html)
    for m in re.finditer(r'href="(https?:[^"]*)"', html):
        assert m.group(1).startswith("https://earthquake.usgs.gov/"), m.group(1)


def test_state_restore_and_save_round_trips_the_store(tmp_path):
    """Cache restore = file copy in, save = file copy out: a second run on the restored store adds 0 alerts."""
    now = datetime.now(timezone.utc)
    h0 = now.replace(minute=0, second=0, microsecond=0)
    feats = [feature(f"x{i}", ms(h0 - timedelta(hours=1 + i // 2, minutes=i)), ms(now), 2.0 + i / 100)
             for i in range(100)]
    feats.append(feature("big", ms(now - timedelta(minutes=5)), ms(now), 9.0))
    db1, db2 = tmp_path / "a.db", tmp_path / "state.db"
    s1 = FakeSession([FakeResp(200, {"features": feats})])
    assert cli.run_once(db1, "all_week", s1, lambda s: None) == 0
    shutil.copy(db1, db2)  # save then restore
    s2 = FakeSession([FakeResp(200, {"features": feats})])
    assert cli.run_once(db2, "all_day", s2, lambda s: None) == 0
    c = store.connect(db2)
    assert c.execute("select count(*) from events").fetchone()[0] == 101
    assert c.execute("select count(*) from alerts").fetchone()[0] == c.execute(
        "select count(distinct event_id||rule) from alerts").fetchone()[0]
    assert len(s1.gets) == 1 and len(s2.gets) == 1
    assert [r["new"] for r in c.execute("select new from runs order by id")] == [101, 0]


def test_prune_keeps_seven_days(tmp_path):
    c = seed(tmp_path / "d.db", n_hours=24 * 9)
    store.prune(c, NOW)
    oldest = c.execute("select min(time) from events").fetchone()[0]
    assert oldest >= (NOW - timedelta(days=7)).isoformat(timespec="milliseconds")


def test_run_with_prune_flag_drops_rows_older_than_seven_days(tmp_path):
    old = datetime.now(timezone.utc) - timedelta(days=9)
    db = tmp_path / "d.db"
    s = FakeSession([FakeResp(200, {"features": [feature("old", ms(old), ms(old), 1.0)]})])
    assert cli.main(["run", "--db", str(db), "--prune"], session=s, sleep=lambda x: None) == 0
    assert store.connect(db).execute("select count(*) from events").fetchone()[0] == 0


def test_alerts_tile_and_rule_label_read_as_words(tmp_path):
    """A reader sees the alert list, the tile and the chart label with no raw rule keys or ISO ids."""
    (tmp_path / "a").mkdir()
    one = build(tmp_path / "a")
    assert "<span>alert in 7 days</span>" in one and "alerts in 7 days" not in one
    db = tmp_path / "d.db"
    c = seed(db)
    c.execute("insert into alerts (created, event_id, rule, value, threshold, n) values (?,?,?,?,?,?)",
              ((NOW - timedelta(minutes=5)).isoformat(timespec="seconds"), "hour:2026-11-28T17:00:00+00:00",
               "hour_count_high", 26, 21.5, 166))
    c.commit()
    site.build_site(db, tmp_path / "site", NOW)
    html = (tmp_path / "site" / "index.html").read_text()
    al = html.split('id="alerts"')[1].split("</section>")[0]
    assert "<b>Large quake</b>" in al and "<b>Busy hour</b>" in al
    assert "hour:2026" not in al and "the 2026-11-28 17:00 UTC hour" in al
    assert 'data-rule="hour_count_high"' in al and 'data-rule="mag_above_p99"' in al  # kept for scripts
    assert "<b>2</b><span>alerts in 7 days</span>" in html
    # The rule label gets a surface-colored halo so a tall bar can't cut through its letters.
    assert re.search(r"text\.thrl\{[^}]*paint-order:stroke", html)
