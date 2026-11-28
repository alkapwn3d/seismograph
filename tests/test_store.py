"""Reading one event twice counts once."""
from seismograph import store


def ev(eid="a", updated="2026-01-01T00:00:01.000+00:00", mag=1.0):
    return {"id": eid, "time": "2026-01-01T00:00:00.000+00:00", "updated": updated,
            "mag": mag, "place": "p", "lon": 0, "lat": 0, "depth_km": 1, "url": "u"}


def test_upsert_counts_event_once(tmp_path):
    c = store.connect(tmp_path / "d.db")
    assert store.upsert_events(c, [ev()]) == (1, 0)
    assert store.upsert_events(c, [ev()]) == (0, 0)
    assert c.execute("select count(*) from events").fetchone()[0] == 1


def test_newer_updated_wins_older_ignored(tmp_path):
    c = store.connect(tmp_path / "d.db")
    store.upsert_events(c, [ev(mag=1.0)])
    assert store.upsert_events(c, [ev(updated="2026-01-01T00:00:09.000+00:00", mag=2.0)]) == (0, 1)
    assert c.execute("select mag from events").fetchone()[0] == 2.0
    assert store.upsert_events(c, [ev(updated="2026-01-01T00:00:05.000+00:00", mag=9.0)]) == (0, 0)
    assert c.execute("select mag from events").fetchone()[0] == 2.0
