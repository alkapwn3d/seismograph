"""Page checks: hours with no run behind them, the fence of the run that judged, escaping, the banner."""
import re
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


def test_event_url_escaped(tmp_path):
    bad = USGS + 'x"onmouseover="alert(1)'
    html = page(tmp_path, [event("a", NOW - timedelta(hours=2), mag=7.0, url=bad)], [FRESH])
    assert 'onmouseover="alert' not in html and "&quot;onmouseover=&quot;" in html


@pytest.mark.parametrize("url", ["https://evil.test/x", "http://earthquake.usgs.gov/x",
                                 "https://earthquake.usgs.gov.evil.test/x"])
def test_link_prefix_check(tmp_path, url):
    html = page(tmp_path, [event("a", NOW - timedelta(hours=2), mag=7.0, url=url)], [FRESH])
    assert url not in html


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


def mk(tmp_path, name):
    d = tmp_path / name
    d.mkdir()
    return d


def text_of(html):
    """Reader-visible text outside the method block."""
    html = re.sub(r"<details><summary>The method.*?</details>", "", html, flags=re.S)
    return re.sub(r"<style>.*?</style>|<script>.*?</script>|<svg.*?</svg>|<[^>]+>", " ", html, flags=re.S)


def test_uncovered_hours_draw_no_data(tmp_path):
    """Two runs, each covering 18 h, leave a gap: the gap is no data, a covered empty hour is 0."""
    evs = hourly([1, 2, 3, 30, 31])
    runs = [ok_run(NOW - timedelta(hours=24), covers_hours=18), ok_run(NOW - timedelta(minutes=10), covers_hours=18)]
    html = page(tmp_path, evs, runs)
    assert "<title>2026-11-27 21:00 UTC: no data</title>" in html
    assert "<title>2026-11-28 14:00 UTC: 0 quakes" in html
    assert "<title>2026-11-27 21:00 UTC: 0 quakes" not in html
    assert "no data" in html.split("Table view of the chart")[1]


def test_alert_line_comes_from_the_judged_hour(tmp_path):
    """The line an hour is drawn against is the one stored when it was judged; unjudged hours are shaded."""
    db = tmp_path / "d.db"
    c = store.connect(db)
    store.upsert_events(c, hourly(range(1, 40)))
    store.record_run(c, **FRESH)
    for h in range(1, 20):
        t = (NOW.replace(minute=0, second=0) - timedelta(hours=h)).isoformat(timespec="seconds")
        c.execute("insert into hours values (?,?,?,?,?)", (t, 1, 7.5, 31, t))
    c.commit()
    c.close()
    site.build_site(db, tmp_path / "o", NOW)
    html = (tmp_path / "o" / "index.html").read_text()
    assert ", line 7.5</title>" in html and 'class="thr"' in html and 'class="nj"' in html
    assert "no line yet" in html


def test_focal_sentence_counts_and_names_the_largest(tmp_path):
    evs = hourly(range(1, 40)) + [event("big", NOW - timedelta(hours=5), mag=6.7, place="5 km N of Somewhere")]
    html = page(tmp_path, evs, [FRESH])
    focal = html.split('class="focal"')[1].split("</p>")[0]
    assert "<b>40</b> earthquakes in the last 7 days" in focal
    assert "<b>M&nbsp;6.7</b>" in focal and "5 km N of Somewhere" in focal
    assert "stat" not in re.findall(r'class="(\w+)"', html)  # no stat tiles


def test_status_line_words(tmp_path):
    ev = [event("a", NOW - timedelta(hours=2))]
    ok = page(mk(tmp_path, "a"), ev, [FRESH])
    assert 'data-state="ok"' in ok and ">Running<" in ok
    assert re.search(r"1 run since <[^>]+>\w{3} \d+ \w{3}, \d\d:\d\d</\w+>, all ok", ok)
    old = page(mk(tmp_path, "o"), ev, [ok_run(NOW - timedelta(hours=30)), FRESH])
    assert "2 of 2 runs ok in the last 24 hours" in old or "1 of 1 runs ok in the last 24 hours" in old
    s = (NOW - timedelta(minutes=5)).isoformat(timespec="seconds")
    bad = page(mk(tmp_path, "b"), ev, [FRESH, dict(started=s, finished=s, status="failed", error="x")])
    assert 'data-state="failed"' in bad and ">Last run failed<" in bad and "1 ok" in bad
    stale = page(mk(tmp_path, "c"), ev, [ok_run(NOW - timedelta(hours=5))])
    assert 'data-state="stale"' in stale and ">Stale<" in stale


def test_run_error_is_not_printed_as_markup(tmp_path):
    s = (NOW - timedelta(minutes=5)).isoformat(timespec="seconds")
    html = page(tmp_path, [event("a", NOW - timedelta(hours=2))],
                [FRESH, dict(started=s, finished=s, status="failed", error="<script>x()</script>")])
    assert "<script>x()" not in html
    assert "&lt;script&gt;x()" in html  # the first line of the last failure is shown, escaped


def test_internal_terms_stay_inside_the_method_block(tmp_path):
    db = tmp_path / "d.db"
    c = store.connect(db)
    store.upsert_events(c, hourly(range(1, 40)))
    store.record_run(c, **FRESH)
    c.execute("insert into alerts (created, event_id, rule, value, threshold, n) values (?,?,?,?,?,?)",
              (NOW.isoformat(timespec="seconds"), "hour:2026-11-28T17:00:00+00:00", "hour_count_high", 30, 7.5, 31))
    c.commit()
    c.close()
    site.build_site(db, tmp_path / "o", NOW)
    html = (tmp_path / "o" / "index.html").read_text()
    text = text_of(html)
    for term in ("fence", "p99", "n=", "percentile", "IQR", "hour_count_high"):
        assert term not in text, term
    assert "30 quakes against 7.5" in text
    assert "fence" in html  # the method block still holds the terms


def test_found_later_only_when_a_run_was_an_interval_late(tmp_path):
    db = tmp_path / "d.db"
    c = store.connect(db)
    store.upsert_events(c, [event("q1", NOW - timedelta(hours=5), mag=6.0), event("q2", NOW - timedelta(hours=2), mag=6.0)])
    store.record_run(c, **FRESH)
    for eid, made in (("q1", NOW), ("q2", NOW - timedelta(hours=2) + timedelta(minutes=10))):
        c.execute("insert into alerts (created, event_id, rule, value, threshold, n) values (?,?,?,?,?,?)",
                  (made.isoformat(timespec="seconds"), eid, "mag_above_p99", 6.0, 5.0, 100))
    c.commit()
    c.close()
    site.build_site(db, tmp_path / "o", NOW)
    html = (tmp_path / "o" / "index.html").read_text()
    items = re.findall(r"<tr[^>]*data-rule[^>]*>(.*?)</tr>", html, re.S)
    assert len(items) == 2
    assert sum("found 5 h later" in i for i in items) == 1 and sum("later" in i for i in items) == 1


def test_map_hover_titles_only_above_the_significance_line(tmp_path):
    evs = [event(f"s{i}", NOW - timedelta(hours=2), mag=2.0 + i / 100) for i in range(30)]
    evs.append(event("big", NOW - timedelta(hours=3), mag=5.5, place="Big place"))
    html = page(tmp_path, evs, [FRESH])
    svg = html.split('class="map"')[1].split("</svg>")[0]
    assert svg.count("<title>") == 1 and "Big place" in svg
    assert svg.count("h.1M") + svg.count("h.1\"") >= 30


def test_head_has_link_preview_tags_and_repo_link_modes(tmp_path):
    ev = [event("a", NOW - timedelta(hours=2))]
    d = mk(tmp_path, "a")
    html = page(d, ev, [FRESH])
    assert '<meta property="og:title"' in html and '<meta property="og:description"' in html
    assert '<a class="repo" hidden>' in html  # the script fills it on a Pages host
    site.build_site(d / "d.db", d / "o2", NOW, repo="https://github.com/owner/name")
    h2 = (d / "o2" / "index.html").read_text()
    assert 'href="https://github.com/owner/name"' in h2


def luminance(hexc):
    v = [int(hexc[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def ratio(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_text_colors_pass_4_5_to_1_in_light_and_dark():
    css = site.CSS
    first, rest = css.split("@media (prefers-color-scheme", 1)
    light = dict(re.findall(r"--([a-z0-9-]+):(#[0-9a-f]{6})", first))
    dark = dict(re.findall(r"--([a-z0-9-]+):(#[0-9a-f]{6})", rest))
    for mode in (light, dark):
        for name in ("text-primary", "text-secondary", "link"):
            assert ratio(mode[name], mode["surface-1"]) >= 4.5, (name, mode[name])


def test_the_page_states_its_self_check(tmp_path):
    from conftest import FakeResp, FakeSession, feature
    from seismograph import cli
    db = tmp_path / "d.db"
    t = NOW - timedelta(hours=3)
    feats = [feature(f"x{i}", int((t - timedelta(minutes=i)).timestamp() * 1000), 0, 2.0 + i / 100) for i in range(60)]
    assert cli.run_once(db, "all_week", FakeSession([FakeResp(200, {"features": feats})]), lambda x: None,
                        now=NOW) == 0
    site.build_site(db, tmp_path / "o", NOW)
    html = (tmp_path / "o" / "index.html").read_text()
    assert re.search(r'id="selfcheck">passed: ', html) and "self-check: " not in html


def alert_page(tmp_path, source, **kw):
    db = tmp_path / "d.db"
    c = store.connect(db)
    store.upsert_events(c, [event("q1", NOW - timedelta(hours=5), mag=6.0)])
    store.record_run(c, **FRESH)
    c.execute("insert into alerts (created, event_id, rule, value, threshold, n, source) values (?,?,?,?,?,?,?)",
              (NOW.isoformat(timespec="seconds"), "q1", "mag_above_p99", 6.0, 5.0, 100, source))
    c.commit()
    c.close()
    site.build_site(db, tmp_path / "o", NOW)
    return (tmp_path / "o" / "index.html").read_text()


def test_history_alerts_are_one_line_with_a_details_list_never_found_later(tmp_path):
    html = alert_page(tmp_path, "history")
    assert "1 alert from the history load on" in html and "found 5 h later" not in html
    assert "No alerts since the history load." in html


def test_withdrawn_alert_shows_as_withdrawn_with_its_new_count(tmp_path):
    db = tmp_path / "d.db"
    c = store.connect(db)
    store.upsert_events(c, hourly(range(1, 40)))
    store.record_run(c, **FRESH)
    c.execute("insert into alerts (created, event_id, rule, value, threshold, n, withdrawn, withdrawn_value) "
              "values (?,?,?,?,?,?,?,?)", (NOW.isoformat(timespec="seconds"), "hour:2026-11-28T17:00:00+00:00",
                                           "hour_count_high", 30, 7.5, 31, NOW.isoformat(timespec="seconds"), 4))
    c.commit()
    c.close()
    site.build_site(db, tmp_path / "o", NOW)
    html = (tmp_path / "o" / "index.html").read_text()
    assert 'class="wd"' in html and "withdrawn: the hour now holds 4" in html


def test_every_absolute_time_is_utc_and_the_page_says_so_once(tmp_path):
    html = alert_page(tmp_path, None)
    assert html.count("Times in UTC") == 1
    assert "toLocaleTimeString" not in html and "toLocaleDateString" not in html
    assert "your time" in html  # local time goes in the title attribute only


def test_page_has_byline_repo_links_and_no_bare_zero_steps(tmp_path):
    html = alert_page(tmp_path, None)
    assert "A portfolio project, built and run end to end by one developer." in html
    assert html.count('class="repo"') >= 3 and "/summary/all_week.geojson" in html
    assert "mbar" not in html and "unusual" not in text_of(html).lower()
    steps = html.split('class="steps"')[1].split("</ol>")[0]
    assert "none this run" not in steps and not re.search(r"<span>0</span>|<span>0 *</span>", steps)
    assert "0 new quakes" in steps and "0 alerts" in steps  # a zero keeps its noun


def test_withdrawn_alert_counts_nowhere_and_the_headline_matches_the_self_check(tmp_path):
    from conftest import FakeResp, FakeSession, feature
    from seismograph import cli, judge
    db = tmp_path / "d.db"
    t = NOW - timedelta(hours=40)
    feats = [feature(f"x{i}", int((t + timedelta(minutes=10 * i)).timestamp() * 1000), 0, 2.0 + (i % 7) / 10)
             for i in range(200)]
    feats += [feature("big", int((t + timedelta(minutes=2005)).timestamp() * 1000), 0, 7.0),
              feature("big2", int((t + timedelta(minutes=2100)).timestamp() * 1000), 0, 7.5)]
    s = lambda f: FakeSession([FakeResp(200, {"features": f})])
    assert cli.run_once(db, "all_week", s(feats), lambda x: None, now=NOW - timedelta(hours=2)) == 0
    feats[-2] = feature("big", int((t + timedelta(minutes=2005)).timestamp() * 1000), 5000, 2.1)
    assert cli.run_once(db, "all_week", s(feats), lambda x: None, now=NOW - timedelta(hours=1)) == 0
    c = store.connect(db)
    row = c.execute("select * from alerts where event_id='big'").fetchone()
    assert row["withdrawn"] is not None  # revised under its stored line, kept and marked
    summary, problems = judge.check(c, NOW)
    assert not problems
    site.build_site(db, tmp_path / "o", NOW)
    html = (tmp_path / "o" / "index.html").read_text()
    focal = html.split('class="focal"')[1].split("</p>")[0]
    n = summary["mag_alerts"]
    assert n >= 1 and (f"{n} large quake" in focal) and f"{n} of" in html.split("<h2>Alerts</h2>")[1][:400]
    assert "withdrawn: magnitude revised to M&nbsp;2.1, under its line M&nbsp;" in html


def test_revised_quake_keeps_the_line_that_judged_it_first(tmp_path):
    from conftest import FakeResp, FakeSession, feature
    from seismograph import cli
    db = tmp_path / "d.db"
    t = NOW - timedelta(hours=40)
    feats = [feature(f"x{i}", int((t + timedelta(minutes=10 * i)).timestamp() * 1000), 0, 2.0 + (i % 7) / 10)
             for i in range(200)]
    s = lambda f: FakeSession([FakeResp(200, {"features": f})])
    cli.run_once(db, "all_week", s(feats), lambda x: None, now=NOW - timedelta(hours=2))
    c = store.connect(db)
    before = c.execute("select judged_thr, judged_n from events where id='x150'").fetchone()
    feats[150] = feature("x150", int((t + timedelta(minutes=1500)).timestamp() * 1000), 5000, 6.0)
    cli.run_once(db, "all_week", s(feats[:150] + feats[151:] + [feats[150]]), lambda x: None, now=NOW - timedelta(hours=1))
    after = c.execute("select judged_thr, judged_n, judged_mag from events where id='x150'").fetchone()
    assert (after["judged_thr"], after["judged_n"]) == (before["judged_thr"], before["judged_n"])
    assert after["judged_mag"] == 6.0


def test_failed_self_check_turns_the_latest_run_into_a_failed_run(tmp_path):
    from seismograph import cli
    db = tmp_path / "d.db"
    c = store.connect(db)
    store.upsert_events(c, hourly(range(1, 40)))  # events never judged: the check must fail
    store.record_run(c, **FRESH)
    n = c.execute("select count(*) from runs").fetchone()[0]
    c.close()
    assert cli.main(["check", "--db", str(db)]) == 1
    c = store.connect(db)
    rows = c.execute("select status, error from runs").fetchall()
    assert len(rows) == n and rows[-1]["status"] == "failed" and rows[-1]["error"].startswith("self-check failed: ")


def test_phone_chart_title_states_the_finding_and_hour_counts_name_their_scope(tmp_path):
    html = alert_page(tmp_path, None)
    assert "Quakes per day, last 7 days" not in html
    h3 = re.findall(r'<h3 class="h[hd]">(.*?)</h3>', html)
    assert len(h3) in (0, 2) and (not h3 or h3[0] == h3[1])


def test_color_variables_reach_the_page_background(tmp_path):
    # Dark mode once showed white side margins: the variables sat on .viz-root, so body's var(--surface-1) was empty.
    html = page(mk(tmp_path, "a"), [event("a", NOW - timedelta(hours=2))], [FRESH])
    css = re.search(r"<style>(.*?)</style>", html, re.S).group(1)
    sels = [s.strip() for s in re.findall(r"([^{}]+)\{[^{}]*--surface-1:", css)]
    assert len(sels) == 3, sels  # light, dark by system setting, dark by data-theme
    assert all(s.startswith(":root") and ".viz-root" not in s for s in sels), sels
    assert re.search(r"body\{[^}]*background:var\(--surface-1\)", css)
