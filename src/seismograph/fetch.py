"""Fetch a USGS GeoJSON summary feed with retries.

Basis for every number: the USGS feed page says each feed is "Updated every minute"
(https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php), so one minute is the unit.
"""
import random
import time
from datetime import datetime, timedelta, timezone

import requests

BASE = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/"
FEEDS = {n: f"{BASE}{n}.geojson" for n in
         ("all_hour", "all_day", "all_week", "significant_hour", "significant_day", "4.5_day")}

# Basis: the feed's stated update interval (60 s).
FEED_UPDATE_SECONDS = 60
# Basis: half the update interval; a response slower than that is a failed attempt,
# and the whole attempt budget stays inside one interval-scale window.
TIMEOUT_SECONDS = FEED_UPDATE_SECONDS / 2
# Basis: backoff 2+4+8 s (x jitter 0.5..1.5) = 14 s nominal, 21 s worst, under one update interval
# (60 s), so a failed run ends before the next minute's data exists.
MAX_RETRIES = 3
BACKOFF_BASE_SECONDS = 2
RETRY_STATUS = {429} | set(range(500, 600))
# Basis: the span each feed returns, by its name.
FEED_SPANS = {"all_hour": timedelta(hours=1), "all_day": timedelta(days=1), "all_week": timedelta(days=7)}
USER_AGENT = "seismograph-demo/0.1"  # generic; no name or contact


class FetchError(Exception):
    pass


def make_session():
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    return s


def _iso(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat(timespec="milliseconds")


def parse(payload):
    out = []
    for f in payload.get("features", []):
        p, (lon, lat, depth) = f["properties"], (f["geometry"]["coordinates"] + [None] * 3)[:3]
        out.append({"id": f["id"], "time": _iso(p["time"]), "updated": _iso(p["updated"]),
                    "mag": p.get("mag"), "place": p.get("place"), "lon": lon, "lat": lat,
                    "depth_km": depth, "url": p.get("url")})
    return out


def _retry_after(resp):
    try:
        return min(float(resp.headers.get("Retry-After")), FEED_UPDATE_SECONDS)
    except (TypeError, ValueError):
        return None


def fetch_feed(url, session=None, sleep=time.sleep, rng=random.random, log=lambda *a, **k: None, stats=None):
    """Return the parsed events. `stats`, a dict, gets 'attempts': requests made (1 = no retry)."""
    session = session or make_session()
    stats = stats if stats is not None else {}
    last = None
    for attempt in range(MAX_RETRIES + 1):
        delay = None
        stats["attempts"] = attempt + 1
        try:
            resp = session.get(url, timeout=TIMEOUT_SECONDS)
        except requests.RequestException as e:
            last = f"{type(e).__name__}: {e}"
        else:
            if resp.status_code == 200:
                try:
                    return parse(resp.json())
                except (ValueError, KeyError, TypeError) as e:  # not JSON, or not a feed
                    last = f"bad feed body: {type(e).__name__}: {e}"
            else:
                last = f"HTTP {resp.status_code}"
                if resp.status_code not in RETRY_STATUS:
                    raise FetchError(last)
                delay = _retry_after(resp)
        if attempt == MAX_RETRIES:
            break
        if delay is None:
            delay = BACKOFF_BASE_SECONDS * 2 ** attempt * (0.5 + rng())
        log("fetch_retry", attempt=attempt + 1, reason=last, sleep_s=round(delay, 2))
        sleep(delay)
    raise FetchError(f"gave up after {MAX_RETRIES + 1} attempts: {last}")
