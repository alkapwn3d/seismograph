"""Thresholds come from stored history, with a minimum n."""
import math
from datetime import datetime, timedelta, timezone

from seismograph import detect


def test_event_flagged_above_history_percentile():
    hist = [1.0] * 99 + [5.0]
    th = detect.mag_threshold(hist)
    assert th is not None and th[1] == 100
    out = detect.detect_events([{"id": "big", "mag": 6.0}, {"id": "small", "mag": 1.0}], hist)
    assert [a["event_id"] for a in out] == ["big"]
    a = out[0]
    assert a["rule"] == "mag_above_p99" and a["n"] == 100 and a["threshold"] == th[0] and a["value"] == 6.0


def test_nothing_when_history_under_min_n():
    hist = [1.0] * (detect.MIN_N_MAG - 1)
    assert detect.mag_threshold(hist) is None
    assert detect.detect_events([{"id": "big", "mag": 9.0}], hist) == []


def test_min_n_derived_from_percentile():
    assert detect.MIN_N_MAG == math.ceil(1 / (1 - detect.MAG_PERCENTILE))


def test_hourly_counts_zero_filled():
    t0 = datetime(2026, 1, 1, 0, tzinfo=timezone.utc)
    times = [t0 + timedelta(minutes=5), t0 + timedelta(hours=3, minutes=1)]
    assert detect.hourly_counts(times, t0, t0 + timedelta(hours=4)) == [1, 0, 0, 1]


def test_hour_flagged_above_fence_and_min_n():
    hour = datetime(2026, 1, 2, 5, tzinfo=timezone.utc)
    hist = [4, 5, 6] * 8
    a = detect.detect_hour(hist, 40, hour)
    assert a and a["rule"] == "hour_count_high" and a["n"] == 24 and a["value"] == 40
    assert a["event_id"] == "hour:2026-01-02T05:00:00+00:00"
    assert detect.detect_hour(hist, 5, hour) is None
    assert detect.detect_hour(hist[:-1], 40, hour) is None
