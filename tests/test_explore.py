"""The quake list and map filters: world area, country, order; one data block."""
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


SPREAD = ["a, Chile", "b, Japan", "c, Alaska", "d, Fiji", "e, CA", "f, Peru", "g, Utah", "h, Tonga",
          "Mid-Atlantic Ridge", "nowhere named"]
CASES = [("", "", "newest"), ("", "", "largest"), ("South America", "", "newest"), ("South America", "Chile", "largest"),
         ("", "Unknown", "newest"), ("Northern America", "", "largest"), ("Asia", "Chile", "newest")]


@pytest.mark.parametrize("area,country,order", CASES)
def test_list_order_is_a_pure_function_of_data_and_controls(area, country, order):
    """'country and world area should be their own list' ... 'order Newest or Largest': shuffled rows give the same list."""
    rows = rows_for(SPREAD * 3)
    want = [r["id"] for r in explore.pick(rows, area, country, order)]
    for seed in range(5):
        shuffled = rows[:]
        random.Random(seed).shuffle(shuffled)
        assert [r["id"] for r in explore.pick(shuffled, area, country, order)] == want


def test_newest_and_largest_orders_and_both_filters():
    """'the list shows every match ... order Newest or Largest'."""
    rows = rows_for(SPREAD * 3)
    newest = explore.pick(rows, "", "", "newest")
    assert len(newest) == 30 and [r["t"] for r in newest] == sorted((r["t"] for r in rows), reverse=True)
    largest = explore.pick(rows, "", "", "largest")
    assert [r["mag"] for r in largest] == sorted((r["mag"] for r in rows), reverse=True)
    chile = explore.pick(rows, "South America", "Chile", "newest")
    assert chile and {r["country"] for r in chile} == {"Chile"}
    assert {r["area"] for r in explore.pick(rows, "South America", "", "newest")} == {"South America"}
    assert explore.pick(rows, "Asia", "Chile", "newest") == []
    assert {r["country"] for r in explore.pick(rows, "", "Unknown", "newest")} == {"Unknown"}


def test_the_how_many_counts_and_default_are_gone():
    """'more doesnt equal better ... more isnt the point'."""
    assert not hasattr(explore, "COUNTS") and not hasattr(explore, "DEFAULT_N") and not hasattr(explore, "SORTS")


def _options(html, sel):
    return re.findall(r">([^<]*)</option>", re.search(rf'<select id="{sel}">(.*?)</select>', html, re.S).group(1))


def test_page_has_two_filter_sets_and_a_newest_five_without_script(tmp_path):
    """'country and world area should be their own list. and the latest and the map should have their own filter. so it wont need the how many.'"""
    evs = [event(f"e{i}", NOW - timedelta(hours=2 + i), mag=3 + (i * 7 % 13) / 10, place=f"p{i}, Chile") for i in range(60)]
    html = page(tmp_path, evs, [FRESH])
    assert "How many" not in html and "Sort by" not in html
    for sel in ("sel-area", "sel-country", "sel-order", "msel-area", "msel-country"):
        assert f'<select id="{sel}">' in html
    assert _options(html, "sel-order") == ["Newest", "Largest"]
    assert "<h2>Latest quakes</h2>" in html and "Largest quakes" not in html
    assert html.count('<div class="ctl"') == 2 and html.count(" hidden>") >= 2  # no script, no controls
    listed = re.findall(r'<li data-id="([^"]+)"', html.split('id="qlist"')[1].split("</ul>")[0])
    assert listed == [f"e{i}" for i in range(5)]  # the 5 newest, the default order
    assert html.count("<script") == 1 and "<script src" not in html


def test_the_no_script_list_is_the_five_newest_not_the_five_largest(tmp_path):
    """'the page shows a static list of the 5 newest quakes' (it showed the 5 largest)."""
    evs = [event(f"e{i}", NOW - timedelta(hours=2 + i), mag=2 + i / 10, place="a, Chile") for i in range(12)]
    html = page(tmp_path, evs, [FRESH])
    assert re.findall(r'<li data-id="([^"]+)"', html.split('id="qlist"')[1].split("</ul>")[0]) == [f"e{i}" for i in range(5)]


def _node(rows, expr):
    q = [[r["id"], r["lon"], r["lat"], r["mag"], r["t"], r["depth_km"], r["place"], 0] for r in rows]
    c = sorted({(r["country"], r["area"]) for r in rows})
    for r, row in zip(rows, q):
        row[7] = c.index((r["country"], r["area"]))
    script = ("const fs=require('fs');new Function(fs.readFileSync(process.argv[1],'utf8'))();"
              "const a=JSON.parse(fs.readFileSync(0,'utf8'));console.log(JSON.stringify(" + expr + "))")
    return script, {"q": q, "c": [list(x) for x in c]}


def _run_node(tmp_path, rows, expr):
    script, payload = _node(rows, expr)
    f = tmp_path / "x.js"
    f.write_text(explore.JS)
    return json.loads(subprocess.run(["node", "-e", script, str(f)], input=json.dumps(payload), capture_output=True,
                                     text=True, check=True).stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
@pytest.mark.parametrize("area,country,order", CASES)
def test_script_pick_matches_python_pick_on_shuffled_rows(tmp_path, area, country, order):
    """The page script and explore.pick give one list: the list on screen is the list the tests check."""
    rows = rows_for(SPREAD * 3)
    random.Random(7).shuffle(rows)
    got = _run_node(tmp_path, rows, f"SEISMO.pick(a.q,a.c,{json.dumps(area)},{json.dumps(country)},{json.dumps(order)}).map(r=>r[0])")
    assert got == [r["id"] for r in explore.pick(rows, area, country, order)]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_menus_come_from_the_data_and_keep_unknown(tmp_path):
    """'Country and World area as their own dropdowns': options are what this week holds, Unknown included, last."""
    rows = rows_for(["a, Chile", "b, Japan", "c, Peru", "nowhere named"])
    out = _run_node(tmp_path, rows, "{areas:SEISMO.areas(a.c),all:SEISMO.countries(a.c,''),sa:SEISMO.countries(a.c,'South America')}")
    assert out["areas"] == ["Eastern Asia", "South America", "Unknown"]
    assert out["all"] == ["Chile", "Japan", "Peru", "Unknown"] and out["sa"] == ["Chile", "Peru"]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_match_line_in_words(tmp_path):
    """A line says how many quakes match, in words; none says so."""
    got = _run_node(tmp_path, [], "[0,1,214].map(SEISMO.countText)")
    assert got == ["No quakes match these filters.", "1 quake matches", "214 quakes match"]


EVS = [event(f"e{i}", NOW - timedelta(hours=2 + i), mag=3 + (i * 7 % 13) / 50, place=SPREAD[i % 10]) for i in range(60)]


def _prepared(evs):
    return explore.prepare([dict(id=e["id"], lon=e["lon"], lat=e["lat"], mag=e["mag"], place=e["place"], time=e["time"],
                                 depth_km=3.0, url=e["url"]) for e in evs])


def _dom(tmp_path, evs, frag):
    page(tmp_path, evs, [FRESH])
    url = f"file://{tmp_path / 'o' / 'index.html'}{frag}"
    return subprocess.run(["chromium", "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=2000",
                           "--dump-dom", url], capture_output=True, text=True, timeout=60).stdout


def _ids(dom, ul):
    return re.findall(r'<li data-id="([^"]+)"', dom.split(f'id="{ul}"')[1].split("</ul>")[0])


def _sel(dom, sel):
    return _options(dom, sel)


needs_chromium = pytest.mark.skipif(not shutil.which("chromium"), reason="chromium not installed")


@needs_chromium
def test_default_view_lists_every_quake_newest_first_with_menus_from_the_data(tmp_path):
    """'the list shows every match in a scroll box' ... 'Country and World area as their own dropdowns'."""
    dom = _dom(tmp_path, EVS, "")
    rows = _prepared(EVS)
    assert _ids(dom, "qlist") == [r["id"] for r in explore.pick(rows, "", "", "newest")] and len(_ids(dom, "qlist")) == 60
    assert re.search(r'id="qcount"[^>]*>60 quakes match<', dom)
    areas = sorted({r["area"] for r in rows} - {"Unknown"}) + ["Unknown"]
    countries = sorted({r["country"] for r in rows} - {"Unknown"}) + ["Unknown"]
    assert _sel(dom, "sel-area") == ["All"] + areas and _sel(dom, "msel-area") == ["All"] + areas
    assert _sel(dom, "sel-country") == ["All"] + countries and _sel(dom, "msel-country") == ["All"] + countries
    assert _sel(dom, "sel-order") == ["Newest", "Largest"]


@needs_chromium
def test_list_filter_in_the_link_and_country_follows_area(tmp_path):
    """'Country and World area as their own dropdowns' ... state in the link."""
    rows = _prepared(EVS)
    dom = _dom(tmp_path, EVS, "#area=South%20America&country=Chile&order=largest")
    assert _ids(dom, "qlist") == [r["id"] for r in explore.pick(rows, "South America", "Chile", "largest")]
    dom = _dom(tmp_path, EVS, "#area=South%20America&order=newest")
    assert _ids(dom, "qlist") == [r["id"] for r in explore.pick(rows, "South America", "", "newest")]
    assert _sel(dom, "sel-country") == ["All", "Chile", "Peru"]
    assert re.search(r'id="qcount"[^>]*>\d+ quakes match<', dom)


@needs_chromium
def test_a_country_outside_the_area_and_unknown_values_fall_back(tmp_path):
    """An unknown value falls back to All or Newest; a country outside the new area resets to All."""
    rows = _prepared(EVS)
    dom = _dom(tmp_path, EVS, "#area=Eastern%20Asia&country=Chile&order=sideways&marea=Nowhere&mcountry=Nowhere")
    assert _ids(dom, "qlist") == [r["id"] for r in explore.pick(rows, "Eastern Asia", "", "newest")]
    assert len(re.findall(r'<circle class="hot"', dom)) == 60
    dom = _dom(tmp_path, EVS, "#area=Atlantis")
    assert _ids(dom, "qlist") == [r["id"] for r in explore.pick(rows, "", "", "newest")]


@needs_chromium
def test_unknown_stays_a_choice_and_filters(tmp_path):
    rows = _prepared(EVS)
    dom = _dom(tmp_path, EVS, "#country=Unknown")
    got = _ids(dom, "qlist")
    assert got and got == [r["id"] for r in explore.pick(rows, "", "Unknown", "newest")]


@needs_chromium
def test_map_has_its_own_filter_and_shows_exactly_its_matches_in_colour(tmp_path):
    """'the latest and the map should have their own filter': the map's coloured dots are its own matches, not the list's."""
    rows = _prepared(EVS)
    dom = _dom(tmp_path, EVS, "#area=South%20America&country=Chile&marea=Eastern%20Asia&mcountry=Japan")
    hot = re.findall(r'<circle class="hot"[^>]*data-id="([^"]+)"', dom)
    want = [r["id"] for r in explore.pick(rows, "Eastern Asia", "Japan", "newest")]
    assert want and sorted(hot) == sorted(want)
    assert _ids(dom, "qlist") == [r["id"] for r in explore.pick(rows, "South America", "Chile", "newest")]
    assert _sel(dom, "msel-country") == ["All", "Japan"]  # the map pair follows its own area
    assert 'class="faint"' in dom and 'class="hnum"' not in dom  # the week's picture stays; no list numbers


def test_russia_east_of_the_urals_is_northern_asia():
    """The top quake near Yelizovo, Kamchatka, is not in Eastern Europe: Russia splits at 60 E."""
    assert geo.locate("62 km NNW of Yelizovo, Russia", 159.0) == ("Russia", "Northern Asia")
    assert geo.locate("10 km S of Moscow, Russia", 37.6) == ("Russia", "Eastern Europe")


def test_a_name_shared_by_country_and_area_shows_once(tmp_path):
    html = page(tmp_path, [event("a", NOW - timedelta(hours=2), mag=5.9, place="Balleny Islands region")], [FRESH])
    assert "Antarctica, Antarctica" not in html and ">Antarctica</span>" in html


DRIVER = """<script>(function(){
var $=function(i){return document.getElementById(i)},out={};
function set(id,v){var s=$(id);s.value=v;s.dispatchEvent(new Event('change',{bubbles:true}))}
function opts(id){return [].map.call($(id).options,function(o){return o.value})}
function ids(ul){return [].map.call($(ul).querySelectorAll('li'),function(l){return l.dataset.id})}
function mags(){return [].map.call($('qlist').querySelectorAll('li b'),function(b){return parseFloat(b.textContent.replace(/[^0-9.]/g,''))})}
function hot(){return [].map.call(document.querySelectorAll('circle.hot'),function(c){return c.dataset.id})}
out.dark=matchMedia('(prefers-color-scheme: dark)').matches;
set('sel-area','South America');
out.countries=opts('sel-country');out.count=$('qcount').textContent;out.listIds=ids('qlist');out.hash1=location.hash;
set('sel-order','largest');out.mags=mags();out.hash2=location.hash;
var before=ids('qlist');
set('msel-area','Eastern Asia');set('msel-country','Japan');
out.hot=hot();out.listSame=JSON.stringify(before)===JSON.stringify(ids('qlist'));out.hash3=location.hash;
var p=document.createElement('pre');p.id='drive';p.textContent=JSON.stringify(out);document.body.appendChild(p)})()</script></body>"""


@needs_chromium
def test_changing_the_dropdowns_updates_menus_count_order_map_and_link(tmp_path):
    """'Country and World area as their own dropdowns, the quake list and the map each with their own pair': driven by change events."""
    page(tmp_path, EVS, [FRESH])
    driven = tmp_path / "o" / "driven.html"
    driven.write_text((tmp_path / "o" / "index.html").read_text().replace("</body>", DRIVER))
    dom = subprocess.run(["chromium", "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=2000",
                          "--dump-dom", f"file://{driven}"], capture_output=True, text=True, timeout=60).stdout
    out = json.loads(htmllib.unescape(re.search(r'<pre id="drive">(.*?)</pre>', dom, re.S).group(1)))
    rows = _prepared(EVS)
    sa = explore.pick(rows, "South America", "", "newest")
    assert out["countries"] == ["", "Chile", "Peru"]
    assert out["listIds"] == [r["id"] for r in sa] and out["count"] == f"{len(sa)} quakes match"
    assert "area=South%20America" in out["hash1"]
    assert out["mags"] == sorted(out["mags"], reverse=True) and "order=largest" in out["hash2"]
    want = [r["id"] for r in explore.pick(rows, "Eastern Asia", "Japan", "newest")]
    assert want and sorted(out["hot"]) == sorted(want) and out["listSame"]
    assert all(k in out["hash3"] for k in ("area=South%20America", "country=", "order=largest", "marea=Eastern%20Asia",
                                           "mcountry=Japan"))
    # reload with that hash: all five values come back
    back = _dom(tmp_path, EVS, out["hash3"])
    assert _ids(back, "qlist") == [r["id"] for r in explore.pick(rows, "South America", "", "largest")]
    assert sorted(re.findall(r'<circle class="hot"[^>]*data-id="([^"]+)"', back)) == sorted(want)
    assert _sel(back, "msel-country") == ["All", "Japan"] and _sel(back, "sel-country") == ["All", "Chile", "Peru"]
