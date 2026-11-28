"""Page checks: hours with no run behind them, the fence of the run that judged, escaping, the banner."""
import shutil
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from seismograph import site, store

NOW = datetime(2026, 11, 28, 18, 30, tzinfo=timezone.utc)
USGS = "https://earthquake.usgs.gov/earthquakes/eventpage/"
T15 = NOW.replace(minute=15)


def iso(dt):
    return dt.isoformat(timespec="milliseconds")


def event(eid, t, mag=2.0, place="P", url=None):
    return {"id": eid, "time": iso(t), "updated": iso(t), "mag": mag, "place": place, "lon": 1.0,
            "lat": 2.0, "depth_km": 3.0, "url": url or USGS + eid}


def hourly(hours, per=1, tag="a"):
    return [event(f"{tag}{h}_{k}", T15 - timedelta(hours=h, minutes=-k)) for h in hours for k in range(per)]


def page(tmp_path, events, runs, now=NOW):
    """runs: kwargs dicts for store.record_run."""
    db = tmp_path / "d.db"
    c = store.connect(db)
    store.upsert_events(c, events)
    for r in runs:
        store.record_run(c, **r)
    c.close()
    site.build_site(db, tmp_path / "o", now)
    return (tmp_path / "o" / "index.html").read_text()


def ok_run(started, covers_hours=24, **kw):
    s = started.isoformat(timespec="seconds")
    return dict(started=s, finished=s, status="ok",
                covers_from=(started - timedelta(hours=covers_hours)).isoformat(timespec="seconds"), **kw)


FRESH = ok_run(NOW - timedelta(minutes=10))


def busiest(html):
    stats = html.split('class="stats"')[1].split("</div></div>")
    return next(s for s in stats if "Busiest hour" in s)


def test_uncovered_hours_draw_no_data(tmp_path):
    """Two runs, each covering 18 h, leave a gap: the gap draws as no data, a covered empty hour as 0."""
    evs = hourly([1, 2, 3, 30, 31])
    runs = [ok_run(NOW - timedelta(hours=24), covers_hours=18), ok_run(NOW - timedelta(minutes=10), covers_hours=18)]
    html = page(tmp_path, evs, runs)
    assert 'data-t="2026-11-27 21:00 UTC: no data"' in html     # between the two runs' reach
    assert 'data-t="2026-11-28 14:00 UTC: 0 events"' in html     # covered, empty
    assert 'data-t="2026-11-27 21:00 UTC: 0 events"' not in html
    assert "no data" in html.split("<details>")[1]               # the table says it too


def test_page_fence_matches_run(tmp_path):
    """The fence line and its n are the ones stored by the run that judged."""
    html = page(tmp_path, hourly(range(1, 40)), [ok_run(NOW - timedelta(minutes=10), 48, hour_fence=7.5, hour_n=31)])
    assert "alert above 7.5 (n=31 hours)" in html


def test_page_without_fence_names_n_so_far(tmp_path):
    html = page(tmp_path, hourly(range(1, 40)), [ok_run(NOW - timedelta(minutes=10), 48, hour_fence=None, hour_n=23)])
    assert "alert above" not in html and "23 so far" in html


def test_busiest_hour_picks_max_and_names_tie(tmp_path):
    evs = hourly(range(1, 6)) + hourly([3], per=3, tag="x")          # hour -3 holds 4, the rest 1
    html = page(tmp_path / "one", evs, [FRESH]) if (tmp_path / "one").mkdir() is None else ""
    assert "4 events" in busiest(html) and "2026-11-28 15:00 UTC" in busiest(html) and "tied" not in busiest(html)
    html = page(tmp_path / "two", evs + hourly([5], per=3, tag="y"), [FRESH]) if (tmp_path / "two").mkdir() is None else ""
    assert "4 events" in busiest(html) and "tied with 1 other hour" in busiest(html)


def test_event_url_escaped(tmp_path):
    bad = USGS + 'x"onmouseover="alert(1)'
    html = page(tmp_path, [event("a", NOW - timedelta(hours=2), mag=7.0, url=bad)], [FRESH])
    assert 'onmouseover="alert' not in html and "&quot;onmouseover=&quot;" in html


@pytest.mark.parametrize("url", ["https://evil.test/x", "http://earthquake.usgs.gov/x",
                                 "https://earthquake.usgs.gov.evil.test/x"])
def test_link_prefix_check(tmp_path, url):
    html = page(tmp_path, [event("a", NOW - timedelta(hours=2), mag=7.0, url=url)], [FRESH])
    assert url not in html


def test_run_error_escaped(tmp_path):
    s = (NOW - timedelta(minutes=5)).isoformat(timespec="seconds")
    html = page(tmp_path, [event("a", NOW - timedelta(hours=2))],
                [FRESH, dict(started=s, finished=s, status="failed", error="<script>x()</script>")])
    assert "<script>x()" not in html and "&lt;script&gt;x()" in html


def test_stale_banner_threshold(tmp_path):
    """The built page carries the 2 h threshold; run in node, the banner shows after it and not before."""
    html = page(tmp_path, [event("a", NOW - timedelta(hours=2))], [FRESH])
    assert 'data-max-age-ms="7200000"' in html
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    script = (
        "const js=process.argv[1];const lastOk='2026-11-28T18:20:00+00:00';const out=[];"
        "for(const m of [119,121]){const b={hidden:true,dataset:{lastOk,maxAgeMs:'7200000'}};"
        "const document={getElementById:id=>id==='stale'?b:null};const real=Date.now;"
        "Date.now=()=>Date.parse(lastOk)+m*60000;new Function('document',js)(document);Date.now=real;"
        "out.push(b.hidden)}console.log(JSON.stringify(out))")
    r = subprocess.run([node, "-e", script, site.JS], capture_output=True, text=True, timeout=30)
    assert r.stdout.strip() == "[true,false]", r.stderr
