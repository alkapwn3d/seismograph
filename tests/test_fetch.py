"""A fetch that retries what is transient and fails loud when it cannot get the data."""
import pytest
import requests
from conftest import FakeResp, FakeSession, feature

from seismograph import fetch


def run(script, **kw):
    s = FakeSession(script)
    sleeps = []
    out = fetch.fetch_feed("https://feed.test/x.geojson", session=s,
                           sleep=sleeps.append, rng=lambda: 0.5, **kw)
    return s, sleeps, out


def test_retry_on_5xx_then_success():
    s, sleeps, out = run([FakeResp(503), FakeResp(500), FakeResp(200, {"features": [feature("a", 0, 0, 1.0)]})])
    assert len(s.gets) == 3 and len(sleeps) == 2
    assert out[0]["id"] == "a"


def test_429_honours_retry_after():
    s, sleeps, _ = run([FakeResp(429, headers={"Retry-After": "7"}), FakeResp(200)])
    assert sleeps == [7]


def test_retry_after_capped_at_feed_interval():
    s, sleeps, _ = run([FakeResp(429, headers={"Retry-After": "9999"}), FakeResp(200)])
    assert sleeps == [fetch.FEED_UPDATE_SECONDS]


def test_timeout_and_connect_error_then_success():
    s, sleeps, _ = run([requests.Timeout("t"), requests.ConnectionError("c"), FakeResp(200)])
    assert len(s.gets) == 3
    assert all(g[1] == fetch.TIMEOUT_SECONDS for g in s.gets)


def test_gives_up_at_cap_and_fails_loud():
    script = [FakeResp(503)] * (fetch.MAX_RETRIES + 1)
    s = FakeSession(script)
    sleeps = []
    with pytest.raises(fetch.FetchError):
        fetch.fetch_feed("https://feed.test/x", session=s, sleep=sleeps.append, rng=lambda: 0.5)
    assert len(s.gets) == fetch.MAX_RETRIES + 1 and len(sleeps) == fetch.MAX_RETRIES


def test_4xx_not_retried():
    s = FakeSession([FakeResp(404)])
    with pytest.raises(fetch.FetchError):
        fetch.fetch_feed("https://feed.test/x", session=s, sleep=lambda x: None, rng=lambda: 0.5)
    assert len(s.gets) == 1


def test_parse_times_utc_iso():
    _, _, out = run([FakeResp(200, {"features": [feature("a", 1700000000000, 1700000060000, 2.5, lon=10, lat=20, depth=5)]})])
    e = out[0]
    assert e["time"] == "2023-11-14T22:13:20.000+00:00"
    assert e["updated"] > e["time"] and (e["lon"], e["lat"], e["depth_km"]) == (10, 20, 5)


def test_user_agent_is_generic():
    s = fetch.make_session()
    assert s.headers["User-Agent"] == "seismograph-demo/0.1"
