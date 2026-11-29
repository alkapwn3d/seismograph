"""Thresholds come from stored history, with a minimum n."""
import math
from datetime import datetime, timedelta, timezone

from seismograph import detect


def test_threshold_is_the_nearest_rank_percentile():
    hist = [1.0] * 99 + [5.0]
    th = detect.mag_threshold(hist)
    assert th == (1.0, 100)


def test_nothing_when_history_under_min_n():
    hist = [1.0] * (detect.MIN_N_MAG - 1)
    assert detect.mag_threshold(hist) is None


def test_min_n_derived_from_percentile():
    assert detect.MIN_N_MAG == math.ceil(1 / (1 - detect.MAG_PERCENTILE))


def test_hourly_counts_zero_filled():
    t0 = datetime(2026, 1, 1, 0, tzinfo=timezone.utc)
    times = [t0 + timedelta(minutes=5), t0 + timedelta(hours=3, minutes=1)]
    assert detect.hourly_counts(times, t0, t0 + timedelta(hours=4)) == [1, 0, 0, 1]


def test_hours_before_the_start_are_not_counted_in_hour_zero():
    t0 = datetime(2026, 1, 1, 0, tzinfo=timezone.utc)
    times = [t0 - timedelta(minutes=30), t0 + timedelta(minutes=5)]
    assert detect.hourly_counts(times, t0, t0 + timedelta(hours=2)) == [1, 0]


def test_fence_needs_the_minimum_n():
    hist = [4, 5, 6] * 8
    assert detect.hour_fence(hist) is not None and detect.hour_fence(hist[:-1]) is None
    assert detect.hour_fence(hist) < 40
