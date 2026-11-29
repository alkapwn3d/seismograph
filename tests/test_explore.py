"""The largest-quakes list controls and the map that follows them: count, sort, country, world area, one data block."""
import html as htmllib
import json
import random
import re
import shutil
import subprocess
from datetime import timedelta

import pytest

from seismograph import explore, geo, site, store
from test_page import FRESH, NOW, event, page


def rows_for(places, base_mag=3.0):
    out = []
    for i, p in enumerate(places):
        e = event(f"id{i}", NOW - timedelta(hours=2 + 7 * i), mag=base_mag + i / 10, place=p)
        out.append(e)
    return explore.prepare(out)


def data_of(html):
    return json.loads(htmllib.unescape(re.search(r'<template id="qdata">(.*?)</template>', html, re.S).group(1)))


@pytest.mark.parametrize("place,country,area", [
    ("62 km NNW of Yelizovo, Russia", "Russia", "Eastern Europe"),
    ("5 km W of Cobb, CA", "United States", "Northern America"),
    ("7 km S of Kapaau, Hawaii", "United States", "Northern America"),
    ("3 km N of Guánica, Puerto Rico", "Puerto Rico", "Caribbean"),
    ("Fiji region", "Fiji", "Melanesia"),
    ("south of the Fiji Islands", "Fiji", "Melanesia"),
    ("west of Macquarie Island", "Australia", "Australia and New Zealand"),
    ("Mid-Atlantic Ridge", "Atlantic Ocean", "Atlantic Ocean"),
    ("western Indian-Antarctic Ridge", "Southern Ocean", "Southern Ocean"),
    ("somewhere nobody named", "Unknown", "Unknown"),
    ("", "Unknown", "Unknown"),
])
def test_country_and_world_area_from_the_place_text(place, country, area):
    """'sort by country or day or region' where region = World area (UN M49 subregion); sea quakes take a named area."""
    assert geo.locate(place) == (country, area)


def test_georgia_state_and_country_split_by_longitude():
    assert geo.locate("9 km NW of Linwood, Georgia", -85.3)[0] == "United States"
    assert geo.locate("5 km N of Tbilisi, Georgia", 44.8) == ("Georgia", "Western Asia")


@pytest.mark.parametrize("sort", ["mag", "country", "day", "area"])
def test_list_order_is_a_pure_function_of_data_and_controls(sort):
    """'i want to sort by country or day or region': shuffled rows give the same order."""
    rows = rows_for(["A, Chile", "B, Japan", "C, Alaska", "D, Fiji", "E, CA", "F, Peru", "G, Utah", "H, Tonga",
                     "Mid-Atlantic Ridge", "nowhere named"] * 3)
    want = [(g, r["id"]) for g, r in explore.order(rows, 12, sort)]
    for seed in range(5):
        shuffled = rows[:]
        random.Random(seed).shuffle(shuffled)
        assert [(g, r["id"]) for g, r in explore.order(shuffled, 12, sort)] == want
    assert len(want) == 12


def test_sort_keys_and_headings():
    rows = rows_for(["x, Chile", "y, Japan", "z, nowhere named", "w, Chile"])
    by_country = explore.order(rows, 4, "country")
    assert [g for g, _ in by_country] == ["Chile", "Chile", "Japan", "Unknown"]
    assert [r["mag"] for g, r in by_country[:2]] == sorted((r["mag"] for _, r in by_country[:2]), reverse=True)
    days = explore.order(rows, 4, "day")
    assert [r["t"] // 86400 for _, r in days] == sorted((r["t"] // 86400 for _, r in days), reverse=True)
    assert explore.order(rows, 2, "mag")[0][1]["mag"] == max(r["mag"] for r in rows)


def test_page_has_count_and_sort_selects_and_todays_list_without_script(tmp_path):
    """'change the list count. 5, 10, 25, 50' and 'sort by country or day or region'."""
    html = page(tmp_path, [event(f"e{i}", NOW - timedelta(hours=2 + i), mag=3 + i / 10, place=f"p{i}, Chile")
                           for i in range(60)], [FRESH])
    n = re.search(r'<select id="sel-n">(.*?)</select>', html, re.S).group(1)
    assert re.findall(r'value="(\d+)"', n) == ["5", "10", "25", "50"] and 'value="5" selected' in n
    s = re.search(r'<select id="sel-sort">(.*?)</select>', html, re.S).group(1)
    assert re.findall(r">([^<]+)</option>", s) == ["Magnitude", "Country", "Day", "World area"]
    assert '<div class="ctl" id="ctl" hidden>' in html  # no script, no controls
    assert html.split('id="qlist"')[1].split("</ul>")[0].count("<li ") == 5
    assert html.count("<script") == 1 and "<script src" not in html


def test_one_data_block_covers_every_stored_quake_and_feeds_list_and_map(tmp_path):
    """'i want the filter to apply to the map as well': list and map read the same block."""
    evs = [event(f"e{i}", NOW - timedelta(hours=2 + i), mag=2 + i / 100, place=f"p{i}, Peru") for i in range(40)]
    html = page(tmp_path, evs, [FRESH])
    d = data_of(html)
    assert sorted(r[0] for r in d["q"]) == sorted(e["id"] for e in evs)
    assert d["c"] == [["Peru", "South America"]]
    assert html.count('id="qdata"') == 1 and "<script src" not in html


def test_data_block_escapes_markup_in_place_text(tmp_path):
    html = page(tmp_path, [event("a", NOW - timedelta(hours=2), mag=5, place="</template><b>x & y")], [FRESH])
    assert "<b>x" not in html
    assert data_of(html)["q"][0][6] == "</template><b>x & y"


def test_unknown_places_counted_for_the_build_log(tmp_path):
    db = tmp_path / "d.db"
    c = store.connect(db)
    store.upsert_events(c, [event("a", NOW, mag=4, place="nowhere named"), event("b", NOW, mag=4, place="x, Chile")])
    c.close()
    assert site.unknown_places(db) == 1


def _node_pick(rows, n, sort):
    page_js = explore.JS
    q = [[r["id"], r["lon"], r["lat"], r["mag"], r["t"], r["depth_km"], r["place"], r["_ci"]] for r in rows]
    c = sorted({(r["country"], r["area"]) for r in rows})
    for r, row in zip(rows, q):
        row[7] = c.index((r["country"], r["area"]))
    script = "const fs=require('fs');new Function(fs.readFileSync(process.argv[1],'utf8'))();" \
             "const a=JSON.parse(fs.readFileSync(0,'utf8'));" \
             "console.log(JSON.stringify(SEISMO.pick(a.q,a.c,a.n,a.sort).map(x=>[x.group,x.row[0]])))"
    return page_js, script, {"q": q, "c": [list(x) for x in c], "n": n, "sort": sort}


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
@pytest.mark.parametrize("sort", ["mag", "country", "day", "area"])
def test_script_order_matches_python_order_on_shuffled_rows(tmp_path, sort):
    """The page script and explore.order give one order: the list on screen is the list the tests check."""
    rows = rows_for(["A, Chile", "B, Japan", "C, Alaska", "D, Fiji", "E, CA", "F, Peru", "G, Utah", "H, Tonga",
                     "Mid-Atlantic Ridge", "nowhere named"] * 3)
    random.Random(7).shuffle(rows)
    for r in rows:
        r["_ci"] = 0
    js, script, payload = _node_pick(rows, 12, sort)
    f = tmp_path / "x.js"
    f.write_text(js)
    out = subprocess.run(["node", "-e", script, str(f)], input=json.dumps(payload), capture_output=True,
                         text=True, check=True).stdout
    assert json.loads(out) == [[g, r["id"]] for g, r in explore.order(rows, 12, sort)]


@pytest.mark.skipif(not shutil.which("chromium"), reason="chromium not installed")
def test_map_highlights_exactly_the_listed_quakes(tmp_path):
    """The map shows in colour exactly the quakes the list shows, for the view in the link."""
    places = ["a, Chile", "b, Japan", "c, Alaska", "d, Fiji", "e, Peru", "f, Tonga", "g, Utah"]
    evs = [event(f"e{i}", NOW - timedelta(hours=2 + i), mag=3 + i / 50, place=places[i % 7]) for i in range(45)]
    page(tmp_path, evs, [FRESH])
    url = f"file://{tmp_path / 'o' / 'index.html'}#n=25&sort=area"
    dom = subprocess.run(["chromium", "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=2000",
                          "--dump-dom", url], capture_output=True, text=True, timeout=60).stdout
    listed = re.findall(r'<li data-id="([^"]+)"', dom.split('id="qlist"')[1].split("</ul>")[0])
    hot = re.findall(r'<circle class="hot"[^>]*data-id="([^"]+)"', dom)
    assert len(listed) == 25 and sorted(hot) == sorted(listed)
    assert [r["id"] for _, r in explore.order(explore.prepare(
        [dict(id=e["id"], lon=e["lon"], lat=e["lat"], mag=e["mag"], place=e["place"], time=e["time"],
              depth_km=3.0, url=e["url"]) for e in evs]), 25, "area")] == listed


def test_russia_east_of_the_urals_is_northern_asia():
    """The top quake near Yelizovo, Kamchatka, is not in Eastern Europe: Russia splits at 60 E."""
    assert geo.locate("62 km NNW of Yelizovo, Russia", 159.0) == ("Russia", "Northern Asia")
    assert geo.locate("10 km S of Moscow, Russia", 37.6) == ("Russia", "Eastern Europe")


def test_a_name_shared_by_country_and_area_shows_once(tmp_path):
    html = page(tmp_path, [event("a", NOW - timedelta(hours=2), mag=5.9, place="Balleny Islands region")], [FRESH])
    assert "Antarctica, Antarctica" not in html and ">Antarctica</span>" in html


def _dom(tmp_path, evs, frag):
    page(tmp_path, evs, [FRESH])
    url = f"file://{tmp_path / 'o' / 'index.html'}{frag}"
    return subprocess.run(["chromium", "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=2000",
                           "--dump-dom", url], capture_output=True, text=True, timeout=60).stdout


@pytest.mark.skipif(not shutil.which("chromium"), reason="chromium not installed")
def test_listed_quakes_at_one_spot_share_one_joined_number_and_page_scrolls_at_zoom_1(tmp_path):
    evs = [event(f"e{i}", NOW - timedelta(hours=2 + i), mag=3 + i / 50, place="a, Chile") for i in range(8)]
    dom = _dom(tmp_path, evs, "#n=5&sort=mag")
    labels = re.findall(r'<text class="hnum"[^>]*>([^<]*)</text>', dom)
    assert labels == ["1,2,3,4,5"] and dom.count('<circle class="hot"') == 5
    assert "touch-action: pan-y" in re.search(r'<svg class="map[^>]*>', dom).group(0)
    assert "Chile, South America" in dom and "Antarctica, Antarctica" not in dom
