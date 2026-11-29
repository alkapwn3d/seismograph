"""Time travel: replay nine days of hourly runs, with prune on, late reports and one missed run.
On every run the self-check passes and each chart hour equals the stored count for that hour.
Guards the defect class "holds on the build store, breaks once time passes"."""
import random
from datetime import datetime, timedelta, timezone

from conftest import FakeResp, FakeSession, feature

from seismograph import cli, judge, site, store

T0 = datetime(2026, 11, 10, 0, 0, tzinfo=timezone.utc)
DAYS = 9
MISSED = 100  # the run at this hour index never happens


def ms(dt):
    return int(dt.timestamp() * 1000)


def master_feed(seed=11):
    """(event time, available_at, id, mag): hourly counts of 1-6 with some spikes; 1 report in 12 arrives 90 min late."""
    rng = random.Random(seed)
    out, k = [], 0
    for h in range(DAYS * 24 + 2):
        n = rng.randint(1, 6) + (30 if h % 37 == 5 else 0)
        for _ in range(n):
            t = T0 + timedelta(hours=h, minutes=rng.randint(0, 59), seconds=rng.randint(0, 59))
            late = timedelta(minutes=90) if rng.random() < 1 / 12 else timedelta(minutes=rng.randint(1, 10))
            out.append((t, t + late, f"e{k}", round(1 + rng.expovariate(0.9), 1)))
            k += 1
    return out


def test_every_run_over_nine_days_passes_the_self_check_and_the_chart_matches_the_store(tmp_path):
    feed = master_feed()
    db = tmp_path / "t.db"
    runs = 0
    for h in range(DAYS * 24):
        if h == MISSED:
            continue
        t = T0 + timedelta(hours=h, minutes=7)
        feats = [feature(i, ms(et), ms(av), m) for et, av, i, m in feed if av <= t and et >= t - timedelta(days=7)]
        assert cli.run_once(db, "all_week", FakeSession([FakeResp(200, {"features": feats})]), lambda x: None,
                            prune=True, now=t) == 0
        c = store.connect(db)
        _, problems = judge.check(c, t)
        assert not problems, (t.isoformat(), problems[:3])
        counts, start = site.hourly_series(c, t + timedelta(minutes=1))
        by_hour = {}
        for (tm,) in c.execute("select time from events"):
            by_hour[tm[:13]] = by_hour.get(tm[:13], 0) + 1
        for i, n in enumerate(counts[:-1]):
            key = (start + timedelta(hours=i)).strftime("%Y-%m-%dT%H")
            assert n == by_hour.get(key, 0), (t.isoformat(), key, n, by_hour.get(key, 0))
        c.close()
        runs += 1
    assert runs == DAYS * 24 - 1
