"""Detectors. Thresholds come from rows stored BEFORE the current run, never the current batch."""
import math
import statistics
from datetime import timedelta

# Basis: the 99th percentile = "top 1% of stored magnitudes" (definitional, a rare-event line).
MAG_PERCENTILE = 0.99
# Basis: a p-th percentile is distinct from the maximum only with n >= 1/(1-p) samples.
MIN_N_MAG = math.ceil(1 / (1 - MAG_PERCENTILE))
# Basis: 24 hourly counts = one full daily cycle of seismic-network reporting.
MIN_N_HOURS = 24
# Basis: Tukey's inner-fence convention, Q3 + 1.5*IQR, an outlier line on the hourly counts.
FENCE_K = 1.5


def mag_threshold(history):
    """Nearest-rank percentile of stored magnitudes, or None under the minimum n."""
    if len(history) < MIN_N_MAG:
        return None
    s = sorted(history)
    return s[math.ceil(MAG_PERCENTILE * len(s)) - 1], len(s)


def detect_events(events, history):
    th = mag_threshold(history)
    if th is None:
        return []
    return [{"event_id": e["id"], "rule": "mag_above_p99", "value": e["mag"],
             "threshold": th[0], "n": th[1]}
            for e in events if e.get("mag") is not None and e["mag"] > th[0]]


def hourly_counts(times, start, end):
    """Counts per hour in [start, end), zero-filled. `times` are datetimes (UTC)."""
    n = int((end - start) / timedelta(hours=1))
    counts = [0] * n
    for t in times:
        i = int((t - start) / timedelta(hours=1))
        if 0 <= i < n:
            counts[i] += 1
    return counts


def hour_fence(history_counts):
    """Upper fence of the hour rule, or None under the minimum n."""
    if len(history_counts) < MIN_N_HOURS:
        return None
    q1, _, q3 = statistics.quantiles(history_counts, n=4)
    return q3 + FENCE_K * (q3 - q1)


def detect_hour(history_counts, count, hour):
    fence = hour_fence(history_counts)
    if fence is None or count <= fence:
        return None
    return {"event_id": f"hour:{hour.isoformat()}", "rule": "hour_count_high", "value": count,
            "threshold": fence, "n": len(history_counts)}
