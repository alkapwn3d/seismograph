"""Static page: one index.html, inline CSS and SVG, a small inline script, no outside asset.

Reader 1 is judging the pipeline, reader 2 is curious about quakes; the order serves them in that order:
status, what it does, the week, map, unusual activity, largest quakes, how it works, footer.
Every absolute time on the page is UTC. The script only turns <time> elements marked "rel" into relative
text ("7 min ago") and puts the reader's local time in the title attribute. Hours no run saw draw as
"no data", never as 0.
"""
import html
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import charts, detect, explore, fetch, judge, store

SCHEDULE_INTERVAL, STALE_AFTER = judge.SCHEDULE_INTERVAL, judge.STALE_AFTER  # one source: judge.py
# Basis: the "N of N runs ok" window is one day of hourly runs.
RUN_WINDOW = timedelta(hours=24)
# taste: six alert rows fit beside the chart; the rest sit behind a details block.
ALERTS_SHOWN = 6
# Basis: a scheduled run is up to one interval plus its start delay after the event; only a find later than
# the point where the page calls a run stale (judge.STALE_AFTER) is a late catch-up worth saying.
LATE_AFTER = STALE_AFTER
# Basis: under one day of run history the "last 24 hours" counts would show the page's own age, not a record.
CREDIT = "Data: U.S. Geological Survey"
LAND_CREDIT = "Coastlines: Natural Earth (public domain)"
USGS_PREFIX = "https://earthquake.usgs.gov/"
TITLE = "Seismograph: an hourly earthquake data pipeline"

# Type scale: ratio 1.25 (major third) on a 16 px base; 0.8 / 1 / 1.25 / 1.563 rem. # taste: the ratio.
# Two weights only, 400 and 600. Colors: neutrals, blue for quakes, orange for the alert line, and the
# fixed status colors for the status mark. Link blue is a darker step so text passes 4.5:1.
CSS = """
:root{color-scheme:light;--surface-1:#fcfcfb;--text-primary:#0b0b0b;--text-secondary:#52514e;
--series-1:#2a78d6;--series-2:#eb6834;--hair:#e1e0d9;--axis:#c3c2b7;--link:#1c5cab}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])){color-scheme:dark;
--surface-1:#1a1a19;--text-primary:#f0efec;--text-secondary:#c3c2b7;--series-1:#3987e5;--series-2:#d95926;
--hair:#2c2c2a;--axis:#383835;--link:#6da7ec}}
:root[data-theme="dark"]{color-scheme:dark;--surface-1:#1a1a19;--text-primary:#f0efec;
--text-secondary:#c3c2b7;--series-1:#3987e5;--series-2:#d95926;--hair:#2c2c2a;--axis:#383835;--link:#6da7ec}
body{margin:0;background:var(--surface-1)}
.viz-root{background:var(--surface-1);color:var(--text-primary);font:400 1rem/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;
max-width:56rem;margin:0 auto;padding:1rem 1.25rem 3rem;font-variant-numeric:tabular-nums}
b,strong,th,h1,h2,h3{font-weight:600}
a{color:var(--link)}
[hidden]{display:none!important}
header{display:flex;justify-content:space-between;align-items:baseline;padding:.5rem 0 1rem;border-bottom:1px solid var(--hair)}
.word{font-size:1rem;font-weight:600;letter-spacing:.02em;color:var(--text-primary);text-decoration:none}
nav a{display:inline-block;margin-left:.75rem;padding:.2rem .35rem;min-height:1.5rem;box-sizing:border-box;font-size:.85rem}
.st{display:flex;flex-wrap:wrap;gap:.25rem 1rem;align-items:center;margin:1.25rem 0 .5rem}
.st .w{font-weight:600}.st .mk{width:.8rem;height:.8rem;margin-right:.4rem;vertical-align:-1px;display:none}
.st[data-state=ok] .m-ok,.st[data-state=stale] .m-warn,.st[data-state=failed] .m-bad,.st[data-state=none] .m-none{display:inline}
.m-ok{fill:#0ca30c}.m-warn{fill:#fab219}.m-bad{fill:#d03b3b}.m-none{fill:none;stroke:var(--text-secondary);stroke-width:1.5}
.dim,small,.key,.ends,figcaption{color:var(--text-secondary);font-size:.8rem}
.strip{width:100%;height:auto;display:block}
.s-ok{fill:#0ca30c}.s-bad{fill:#d03b3b}.s-none{fill:none;stroke:var(--text-secondary);stroke-width:1}
.ends{display:flex;justify-content:space-between;margin-top:2px}
.key{display:flex;flex-wrap:wrap;gap:.1rem 1rem;margin:.5rem 0 0}.key span{white-space:nowrap}.key .wrap{white-space:normal}
.sw{display:inline-block;width:.7rem;height:.7rem;margin-right:.3rem;vertical-align:-1px;box-sizing:border-box}
.sw-ok{background:#0ca30c}.sw-bad{background:#d03b3b}.sw-none{border:1px solid var(--text-secondary)}
.sw-area{background:var(--series-1);opacity:.35}.sw-line{height:0;border-top:2px solid var(--series-2);vertical-align:3px}
.sw-fl{background:var(--series-2);border-radius:50%}.sw-nd{background:var(--hair)}.sw-nj{background:var(--axis);opacity:.5}
.sw-part{border:1px dashed var(--series-1)}.sw-dot{background:var(--series-1);border-radius:50%;opacity:.6}
.what{max-width:40rem;margin:1.5rem 0 0;color:var(--text-secondary)}
.focal{font-size:1.563rem;line-height:1.3;font-weight:400;margin:1.5rem 0 0;max-width:48rem;font-variant-numeric:normal}
.focal b{font-weight:600}
h2{font-size:1.25rem;line-height:1.3;margin:3rem 0 .75rem}
h3{font-size:1rem;margin:1.5rem 0 .25rem}
p,li,dd{max-width:70ch}p{margin:.5rem 0}time{white-space:nowrap}
.map{width:100%;height:auto;display:block;margin-top:.75rem}
.grat{stroke:var(--hair);fill:none;stroke-width:1;vector-effect:non-scaling-stroke}.grat.eq{stroke:var(--axis)}
.land{fill:var(--hair);fill-opacity:.7;stroke:none}
.dots{stroke:var(--series-1);stroke-opacity:.45;stroke-linecap:round;fill:none}
.dot{fill:var(--series-1);fill-opacity:.6;stroke:var(--surface-1);stroke-width:1}
.mlabel{fill:var(--text-primary);font-size:12px;paint-order:stroke;stroke:var(--surface-1);stroke-width:3px;stroke-linejoin:round}
.legend-dots{height:1.25rem;width:auto;vertical-align:middle}.legend-dots text{fill:var(--text-secondary);font-size:11px}
svg text{fill:var(--text-secondary);font-size:11px}
.grid{stroke:var(--hair);stroke-width:1}
.nd{fill:var(--hair);fill-opacity:.7}.nj{fill:var(--axis);fill-opacity:.3}
.area{fill:var(--series-1);fill-opacity:.12}.line{fill:none;stroke:var(--series-1);stroke-width:2;stroke-linejoin:round}
.partial{fill:var(--series-1);fill-opacity:.12;stroke:var(--series-1);stroke-dasharray:3 2}
.thr{fill:none;stroke:var(--series-2);stroke-width:2;stroke-linejoin:round}
.fl{fill:var(--series-2);stroke:var(--surface-1);stroke-width:2}
svg text.thrl,svg text.shade{paint-order:stroke;stroke:var(--surface-1);stroke-width:3px;stroke-linejoin:round}
.h{fill:transparent}
.bar{fill:var(--series-1)}.bar.part{fill-opacity:.45}svg text.val{fill:var(--text-primary)}
.chart-d,.kd{display:none;width:100%;height:auto}.chart-h{width:100%;height:auto;display:block}
.alerts td.q{white-space:nowrap}.wd{color:var(--text-secondary)}.byline{margin:.5rem 0 0}
.hd{display:none}
.quakes{list-style:none;padding:0;margin:.5rem 0}.quakes li{padding:.6rem 0;border-bottom:1px solid var(--hair)}
.quakes .pl{font-weight:600}.quakes .meta{display:flex;flex-wrap:wrap;gap:.1rem .75rem;align-items:center;font-size:.8rem;color:var(--text-secondary)}
.steps{display:grid;grid-template-columns:repeat(5,1fr);gap:0;margin:1rem 0;padding:0;list-style:none;counter-reset:s}
.steps li{padding:.5rem .75rem .5rem 0;border-top:2px solid var(--series-1);margin-right:.5rem}
.steps b{display:block}.steps span{display:block;color:var(--text-secondary);font-size:.8rem}
details{margin:.75rem 0}summary{cursor:pointer}
table{border-collapse:collapse;width:100%;font-size:.8rem;margin-top:.5rem}
td,th{text-align:left;padding:3px 8px;border-bottom:1px solid var(--hair)}td.n,th.n{text-align:right}
dl{display:grid;grid-template-columns:max-content 1fr;gap:.25rem 1rem;margin:.5rem 0;font-size:.9rem}dt{font-weight:600}dd{margin:0}
footer{margin-top:3rem;padding-top:1rem;border-top:1px solid var(--hair);color:var(--text-secondary);font-size:.8rem}
@media (max-width:640px){.chart-h,.kh,.hh{display:none}.hd{display:block}.chart-d{display:block}.kd{display:flex}.mlabel{display:none}
.steps{grid-template-columns:1fr}.focal{font-size:1.25rem}.viz-root{padding:.75rem 1rem 2rem}
dl{grid-template-columns:1fr}}
"""

JS = """(function(){var $=function(i){return document.getElementById(i)},now=Date.now();
function rel(t){var m=Math.floor((now-t)/6e4);if(m<1)return'just now';if(m<60)return m+' min ago';
var h=Math.floor(m/60);if(h<48)return h+' h ago';return Math.floor(h/24)+' d ago'}
var b=$('stale'),lo=b&&Date.parse(b.dataset.lastOk);
if(lo&&Date.now()-lo>Number(b.dataset.maxAgeMs)){b.hidden=false;var s=$('status'),w=$('status-word');
if(s&&s.dataset.state==='ok'){s.dataset.state='stale';if(w)w.textContent='Stale'}}
var ts=document.querySelectorAll?document.querySelectorAll('time[data-f]'):[];
for(var i=0;i<ts.length;i++){var e=ts[i],t=Date.parse(e.getAttribute('datetime')),f=e.dataset.f;if(isNaN(t))continue;
var d=new Date(t);e.title=e.title+' = '+d.toLocaleString(undefined,{weekday:'short',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})+' your time';
if(f==='rel')e.textContent=rel(t)}
var rs=document.querySelectorAll?document.querySelectorAll('a.repo[hidden]'):[],L=typeof location==='object'?location:{hostname:'',pathname:''},h=L.hostname,p=L.pathname.split('/')[1];
if(rs.length&&/\\.github\\.io$/.test(h)&&p){for(var j=0;j<rs.length;j++){rs[j].href='https://github.com/'+h.split('.')[0]+'/'+p;rs[j].hidden=false}}})();"""


def fmt(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def age_text(delta):
    mins = max(int(delta.total_seconds() // 60), 0)
    return f"{mins} min ago" if mins < 60 else f"{mins // 60} h {mins % 60} min ago"


def _dt(s):
    return datetime.fromisoformat(s)


def _count(n, one, many=None):
    """A count with its noun, zero included ("0 updated"), never a bare number."""
    return f"{n:,} {one if n == 1 or many is None else many}"


def _plural(n, word):
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def _day(dt):
    return f"{dt:%a} {dt.day} {dt:%b}"


def _hours_text(td):
    mins = int(td.total_seconds() // 60)
    return f"{mins // 60} h {mins % 60:02d} min"


def tm(dt, f, extra=""):
    """A <time> in UTC; with f="rel" the script shows it relative ("7 min ago"), local time goes in the title."""
    dt = dt.astimezone(timezone.utc)
    shown = {"day": _day(dt), "dt": f"{_day(dt)}, {dt:%H:%M}"}.get(f, fmt(dt))
    return (f'<time datetime="{dt:%Y-%m-%dT%H:%M:%SZ}" data-f="{f}" title="{fmt(dt)}"{extra}>{shown}</time>')


def hourly_series(c, now):
    """(counts, start): zero-filled hourly counts from max(first stored event hour, now-7d) through
    the current (partial) hour. Hours before the first stored event are not drawn."""
    times = [_dt(t) for t in store.event_times(c)]
    cur = now.replace(minute=0, second=0, microsecond=0)
    if not times:
        return [], cur
    floor = cur - timedelta(days=store.HISTORY_DAYS) + SCHEDULE_INTERVAL
    start = max(min(times).replace(minute=0, second=0, microsecond=0), floor)
    return detect.hourly_counts(times, start, cur + timedelta(hours=1)), start


def _link(text, url):
    t = html.escape(text or "unknown place")
    if url and url.startswith(USGS_PREFIX):
        return f'<a href="{html.escape(url, quote=True)}">{t}</a>'
    return t


def _alert_rows(c, cut):
    """Alerts inside the window with the moment each one is about: (when, found_after, rule, row)."""
    out = []
    for a in c.execute("select a.*, ev.place, ev.url, ev.time as ev_time from alerts a "
                       "left join events ev on ev.id=a.event_id order by a.id"):
        if a["event_id"].startswith("hour:"):
            when = _dt(a["event_id"][5:])
            end = when + SCHEDULE_INTERVAL
        elif a["ev_time"]:
            when = end = _dt(a["ev_time"])
        else:
            continue
        if when < cut:
            continue
        out.append((when, _dt(a["created"]) - end, a["rule"], a))
    out.sort(key=lambda t: t[0], reverse=True)
    return out


def _alert_row(when, found, rule, a):
    """One table row: what, where or which hour (UTC), size against its line, then a note."""
    wd = a["withdrawn"] is not None
    if rule == judge.MAG_RULE:
        what, where = "Large quake", f"{_link(a['place'], a['url'])}, {tm(when, 'dt')}"
        size = f"M&nbsp;{a['value']:g} against M&nbsp;{a['threshold']:g}"
    else:
        what, where = "Busy hour", f"the hour from {tm(when, 'dt')}"
        size = f"{int(a['value']):,} quakes against {a['threshold']:.1f}"
    if wd:
        note = (f"withdrawn: magnitude revised to M&nbsp;{a['withdrawn_value']:g}, under its line M&nbsp;{a['threshold']:g}"
                if rule == judge.MAG_RULE else
                f"withdrawn: the hour now holds {int(a['withdrawn_value']):,}, under its line {a['threshold']:.1f}")
    elif a["source"] != "history" and found >= LATE_AFTER:
        note = f"found {round(found / timedelta(hours=1))} h later"
    else:
        note = ""
    cls = ' class="wd"' if wd else ""
    return (f'<tr{cls} data-rule="{html.escape(rule)}"><td>{what}</td><td>{where}</td>'
            f'<td class="q">{size}</td><td>{note}</td></tr>')


def _alert_table(rows):
    return ('<table class="alerts"><tr><th>What</th><th>Where or when (UTC)</th><th>Size against its line</th>'
            "<th></th></tr>" + "".join(rows) + "</table>")


def _status(c, now, runs24):
    """(state, word, last_ok_row_finished) for the status line."""
    last = c.execute("select status from runs order by started desc, id desc limit 1").fetchone()
    last_ok = c.execute("select max(finished) from runs where status='ok'").fetchone()[0]
    if last is None:
        return "none", "No run yet", None
    if last["status"] != "ok":
        return "failed", "Last run failed", last_ok
    if last_ok is None or now - _dt(last_ok) > STALE_AFTER:
        return "stale", "Stale", last_ok
    return "ok", "Running", last_ok


def unknown_places(db):
    """How many stored quakes have a place that maps to no country (for the build log)."""
    c = store.connect(db)
    return sum(r["country"] == "Unknown" for r in explore.prepare(
        c.execute("select id, lon, lat, mag, place, time, depth_km, url from events where mag is not null")))


def _mark_svgs():
    return ('<svg class="mk m-ok" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="5.5"/></svg>'
            '<svg class="mk m-warn" viewBox="0 0 12 12" aria-hidden="true"><path d="M6 .5 11.5 11H.5z"/></svg>'
            '<svg class="mk m-bad" viewBox="0 0 12 12" aria-hidden="true"><path d="M6 .3 11.7 6 6 11.7.3 6z"/></svg>'
            '<svg class="mk m-none" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="4.5"/></svg>')


def build_site(db, out_dir, now, repo=None):
    c = store.connect(db)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    store.write_report(c, Path(out_dir) / "report.csv")
    e = html.escape
    cut = now - timedelta(days=store.HISTORY_DAYS)
    n_events = c.execute("select count(*) from events").fetchone()[0]
    n_runs = c.execute("select count(*) from runs").fetchone()[0]
    no_data = not n_runs and not n_events
    repo_attr = f' href="{e(repo, quote=True)}"' if repo else " hidden"
    state, word, last_ok = _status(c, now, None)
    body = []
    body.append(f'<header><a class="word" href="">Seismograph</a><nav><a class="repo"{repo_attr}>Code and tests</a>'
                f'<a href="#how">How it works</a></nav></header>')
    since = (now - RUN_WINDOW).isoformat(timespec="seconds")
    r24 = c.execute("select count(*) n, sum(status='ok') ok from runs where started >= ?", (since,)).fetchone()
    stale_here = bool(last_ok) and now - _dt(last_ok) > STALE_AFTER
    stale_txt = (f"No successful run since {fmt(_dt(last_ok))} ({age_text(now - _dt(last_ok))})"
                 if last_ok and stale_here else
                 f"No successful run since {fmt(_dt(last_ok))}" if last_ok else "")
    upd = (f'updated {tm(_dt(last_ok), "rel", " id=\"updated\"")}' if last_ok else "no successful run yet")
    first_run = c.execute("select min(started) from runs").fetchone()[0]
    young = first_run is not None and now - _dt(first_run) < RUN_WINDOW
    n_all = c.execute("select count(*) n, sum(status='ok') ok from runs").fetchone()
    runs_ok = (f'{n_all["n"]} run{"" if n_all["n"] == 1 else "s"} since {tm(_dt(first_run), "dt")}, '
               + ("all ok" if n_all["ok"] == n_all["n"] else f'{n_all["ok"] or 0} ok')
               if young else f'{r24["ok"] or 0} of {r24["n"]} runs ok in the last 24 hours')
    body.append(f'<div class="st" id="status" data-state="{state}">'
                f'<span>{_mark_svgs()}<span class="w" id="status-word">{e(word)}</span></span>'
                f'<span>{upd}</span><span>{runs_ok}</span><span class="dim">Times in UTC</span>'
                + (f'<span id="stale"{"" if stale_here else " hidden"} data-last-ok="{e(last_ok)}" '
                   f'data-max-age-ms="{int(STALE_AFTER.total_seconds() * 1000)}">{e(stale_txt)}. '
                   f'The hourly schedule may have stopped.</span>' if last_ok else "") + "</div>")
    if no_data:
        body.append("<p>No data yet: the first run has not stored anything.</p>")
        return _finish(body, now, out_dir, "No data yet.", repo_attr)
    cells, cstart = charts.run_cells(c, now)
    present = [s for s in ("ok", "failed", "none") if s in cells]
    body.append(charts.run_strip(cells, [f"{fmt(cstart + timedelta(hours=i))}: "
                                         f"{ {'ok': 'run ok', 'failed': 'run failed', 'none': 'no run', 'before': ''}[s] }"
                                         for i, s in enumerate(cells)]))
    names = {"ok": "ran ok", "failed": "failed", "none": "no run"}
    body.append('<div class="ends"><span>7 days ago</span><span>now</span></div>')
    body.append('<p class="key">' + "".join(f'<span><i class="sw sw-{ {"ok": "ok", "failed": "bad", "none": "none"}[s] }"></i>'
                                            f'{names[s]}</span>' for s in present)
                + ("<span>one cell per hour</span>" if present else "") + "</p>")
    body.append("<p class=\"what\">Every hour this pulls the USGS earthquake feed, retries when the feed fails, "
                f"stores each quake once, flags large quakes and busy hours and rebuilds this page. "
                f"<a class=\"repo\"{repo_attr}>Code and tests</a></p>")

    counts, start = hourly_series(c, now)
    quakes = explore.prepare(c.execute("select id, lon, lat, mag, place, time, depth_km, url from events "
                                     "where mag is not null"))
    newest = explore.pick(quakes, "", "", "newest")[:explore.NOSCRIPT_N]  # the page without script lists these
    top = explore.pick(quakes, "", "", "largest")[:explore.NOSCRIPT_N]  # the static map names these
    alerts = _alert_rows(c, cut)
    active = [a for a in alerts if a[3]["withdrawn"] is None]  # a withdrawn alert counts nowhere
    n_mag = sum(1 for a in active if a[2] == judge.MAG_RULE)
    n_hour = len(active) - n_mag
    flagged = (f"{_plural(n_mag, 'large quake')} and {_plural(n_hour, 'busy hour')} crossed their alert lines."
               if active else "Nothing crossed an alert line.")
    span_days = max((now - (start if counts else cut)) / timedelta(days=1), 1 / 24)
    per_day = f" (about {n_events / span_days:,.0f} a day)" if span_days >= 1 else ""
    big = (f"The largest, <b>M&nbsp;{top[0]['mag']:g}</b>, was {e(top[0]['place'] or 'at an unknown place')} on "
           f"{tm(_dt(top[0]['time']), 'day')}. " if top else "")
    body.append(f'<p class="focal"><b>{n_events:,}</b> earthquakes in the last 7 days{per_day}. {big}{flagged}</p>')

    # map
    body.append("<h2>Where they happened</h2>")
    body.append(explore.map_controls_html())
    body.append(explore.map_box(charts.world_map(
        quakes, top, lambda ev: e(f"M\u00a0{ev['mag']:g}, {ev['place'] or 'unknown place'}, {fmt(_dt(ev['time']))}"))))
    body.append(f'<p class="key"><span class="wrap">{charts.size_legend()} each dot is one quake, sized by magnitude; '
                f'each whole step up is about 10 times the recorded ground motion.</span></p>')

    # alerts
    body.append("<h2>Alerts</h2>")
    live = [a for a in alerts if a[3]["source"] != "history"]
    hist = [a for a in alerts if a[3]["source"] == "history"]
    n_judged = c.execute("select count(*) from events where judged_thr is not null").fetchone()[0]
    n_jh = c.execute("select count(*) from hours where fence is not null").fetchone()[0]
    if n_judged and n_jh:
        top_pct = 100 - round(detect.MAG_PERCENTILE * 100)
        body.append(f'<p class="dim">{n_mag} of {n_judged:,} judged quakes were among the largest {top_pct}% so far '
                    f'this week; the rule gives about {round(n_judged * top_pct / 100):,} by design. '
                    f'{n_hour} of the {n_jh:,} hours with a line were above it.</p>')
    if live:
        rows = [_alert_row(*a) for a in live]
        body.append(_alert_table(rows[:ALERTS_SHOWN]))
        if len(rows) > ALERTS_SHOWN:
            body.append(f"<details><summary>{len(rows) - ALERTS_SHOWN} more</summary>"
                        + _alert_table(rows[ALERTS_SHOWN:]) + "</details>")
    elif not hist:
        body.append("<p>No alerts in the last 7 days.</p>")
    else:
        body.append("<p>No alerts since the history load.</p>")
    if hist:
        day = min(_dt(a[3]["created"]) for a in hist)
        n_hist = sum(1 for a in hist if a[3]["withdrawn"] is None)
        body.append(f"<p>{_plural(n_hist, 'alert')} from the history load on {tm(day, 'day')}: the first run "
                    f"judged the week already in the feed, so these were found together, not as they happened.</p>"
                    f"<details><summary>The history alerts</summary>"
                    + _alert_table([_alert_row(*a) for a in hist]) + "</details>")
    if counts:
        cur = now.replace(minute=0, second=0, microsecond=0)
        seen = store.covered_hours(c, start, len(counts), cur)
        hrows = {r["hour"]: r for r in c.execute("select * from hours")}
        keys_h = [(start + timedelta(hours=i)).isoformat() for i in range(len(counts))]
        fences = [hrows[k]["fence"] if k in hrows else None for k in keys_h]
        flagged_idx = {i for i, k in enumerate(keys_h) if f"hour:{k}" in
                       {a[3]["event_id"] for a in alerts if a[2] == judge.HOUR_RULE}}

        def tip(i):
            t = start + timedelta(hours=i)
            if not seen[i]:
                return f"{fmt(t)}: no data"
            s = f"{fmt(t)}: {_plural(counts[i], 'quake')}" + (" so far" if i == len(counts) - 1 else "")
            if fences[i] is not None:
                s += f", line {fences[i]:.1f}"
            return s + (", flagged" if i in flagged_idx else "")

        title = (f"{_plural(len(flagged_idx), 'hour')} crossed the alert line in the last 7 days"
                 if flagged_idx else "No hour crossed the alert line in the last 7 days")
        body.append(f'<h3 class="hh">{title}</h3><p class="dim hh">Quakes per hour. Day marks are UTC midnights. '
                    f'Source: USGS.</p><h3 class="hd">{title}</h3>'
                    f'<p class="dim hd">Bars are quakes per UTC day. Hourly counts and alert lines are in the table view '
                    f'below and on a wider screen. Source: USGS.</p>')
        svg, keys = charts.hourly_chart(counts, seen, start, fences, flagged_idx, tip)
        body.append(svg)
        dsvg, part_day = charts.daily_chart(counts, seen, start,
                                            lambda t, tot, part: f"{_day(t)}: {_plural(tot, 'quake')}"
                                            + (" (day not over or not fully seen)" if part else ""))
        body.append(dsvg)
        k = ['<span><i class="sw sw-area"></i>quakes per hour</span>',
             '<span><i class="sw sw-line"></i>alert line</span>' if any(f is not None for f in fences) else "",
             '<span><i class="sw sw-fl"></i>flagged hour</span>' if flagged_idx else "",
             f'<span><i class="sw sw-nj"></i>no line yet: fewer than {detect.MIN_N_HOURS} earlier hours</span>' if "nj" in keys else "",
             '<span><i class="sw sw-nd"></i>no run saw these hours</span>' if "nd" in keys else "",
             '<span><i class="sw sw-part"></i>this hour, not over</span>' if "partial" in keys else ""]
        body.append('<p class="key kh">' + "".join(k) + "</p>")
        body.append('<p class="key kd"><span><i class="sw sw-area"></i>quakes per day (UTC)</span>'
                    + ('<span><i class="sw sw-part"></i>lighter bar: day not over or not fully seen</span>'
                       if part_day else "") + "</p>")
        rows = "".join(
            f"<tr><td>{fmt(start + timedelta(hours=i))}</td><td class=\"n\">{v:,}</td>"
            f"<td class=\"n\">{'' if fences[i] is None else format(fences[i], '.1f')}</td>"
            f"<td>{'flagged' if i in flagged_idx else ''}</td></tr>" if seen[i] else
            f"<tr><td>{fmt(start + timedelta(hours=i))}</td><td class=\"n\">no data</td><td></td><td></td></tr>"
            for i, v in enumerate(counts))
        body.append('<details><summary>Table view of the chart</summary><table><tr><th>Hour</th>'
                    '<th class="n">Quakes</th><th class="n">Alert line</th><th>Flagged</th></tr>'
                    f"{rows}</table></details>")

    # largest quakes: the list, its controls and the one data block the script reads
    body.append('<section id="top5"><h2>Latest quakes</h2>' + explore.controls_html()
                + explore.list_html(newest, tm, _link) + "</section>"
                + explore.data_block(quakes))

    body.append(_how(c, now, state))
    return _finish(body, now, out_dir,
                   f"{n_events:,} quakes in 7 days" + (f", largest M {top[0]['mag']:g}" if top else ""),
                   repo_attr)


def _how(c, now, state):
    e = html.escape
    last = c.execute("select * from runs where status='ok' order by started desc, id desc limit 1").fetchone()
    parts = ['<section id="how"><h2>How it works</h2>']
    if last:
        stamp = last["started"]
        ne = c.execute("select count(*) from events where judged=?", (stamp,)).fetchone()[0]
        nh = c.execute("select count(*) from hours where judged=?", (stamp,)).fetchone()[0]
        retries = "retries used: not recorded" if last["attempts"] is None else \
            f"{_plural(last['attempts'] - 1, 'retry')} used".replace("retrys", "retries")
        label = "The last ok run, step by step." if state == "failed" else "The last run, step by step."
        parts.append(f'<p class="dim">{label}</p><ol class="steps">'
                     f'<li><b>Fetch</b><span>{_count(last["fetched"], "quake", "quakes")}</span><span>{retries}</span></li>'
                     f'<li><b>Store</b><span>{_count(last["new"], "new quake", "new quakes")}</span><span>{_count(last["updated"], "quake updated", "quakes updated")}</span></li>'
                     f'<li><b>Detect</b><span>{_count(ne, "quake judged", "quakes judged")}</span>'
                     f'<span>{_count(nh, "hour judged", "hours judged")}</span></li>'
                     f'<li><b>Alert</b><span>{_count(last["alerts"], "alert", "alerts")}</span>'
                     f'<span>recorded once each</span></li>'
                     f'<li><b>Publish</b><span>built {tm(now, "dt")}</span><span>from the stored data</span></li></ol>')
    since = (now - timedelta(days=store.HISTORY_DAYS)).isoformat(timespec="seconds")
    rr = c.execute("select count(*) n, sum(status='ok') ok, sum(coalesce(attempts,1)-1) retries "
                   "from runs where started >= ?", (since,)).fetchone()
    oks = [_dt(r[0]) for r in c.execute("select started from runs where status='ok' and started >= ? "
                                        "order by started", (since,))]
    marks = oks + [now] if oks else []
    gap = max((b - a for a, b in zip(marks, marks[1:])), default=None)
    fail = c.execute("select started, error from runs where status!='ok' and started >= ? "
                     "order by started desc, id desc limit 1", (since,)).fetchone()
    fail_txt = (f"{tm(_dt(fail['started']), 'dt')}: {e(((fail['error'] or 'no message recorded').strip().splitlines() or [''])[0][:160])}"
                if fail else "none in 7 days")
    summary, problems = judge.check(c, now)
    chk = (f"passed: {summary['hours']:,} hours judged, {summary['hour_alerts']} hour alerts, "
           f"{summary['events']:,} judged quakes, {summary['mag_alerts']} large-quake alerts"
           if not problems else f"failed: {len(problems)} broken ({e(problems[0])})")
    parts.append("<dl>"
                 f"<dt>Run record, 7 days</dt><dd>{rr['ok'] or 0} of {rr['n']} runs ok, "
                 f"{'longest stretch without an ok run ' + _hours_text(gap) + ', ' if gap and gap >= timedelta(minutes=1) else ''}"
                 f"{_plural(int(rr['retries'] or 0), 'retry').replace('retrys', 'retries')} used</dd>"
                 f"<dt>Last failure</dt><dd>{fail_txt}</dd>"
                 f"<dt>Self-check</dt><dd id=\"selfcheck\">{chk}</dd></dl>")
    mt = c.execute("select judged_thr, judged_n from events where judged_thr is not null "
                   "order by time desc limit 1").fetchone()
    ht = c.execute("select fence, n from hours where fence is not null order by hour desc limit 1").fetchone()
    pct = round(detect.MAG_PERCENTILE * 100)
    parts.append(
        "<details><summary>The method, in detail</summary><dl>"
        f"<dt>Large quake</dt><dd>A new quake is flagged when its magnitude is above the {pct}th percentile of "
        f"the magnitudes stored before it, once at least {detect.MIN_N_MAG} are stored. "
        + (f"Latest line: M&nbsp;{mt['judged_thr']:g} (n={mt['judged_n']:,})." if mt else "No line yet.") + "</dd>"
        f"<dt>Busy hour</dt><dd>A complete hour is flagged when its count is above Tukey's upper fence "
        f"(Q3 + {detect.FENCE_K:g} x IQR) of the hours a run saw before it, once at least {detect.MIN_N_HOURS} "
        f"hours exist. "
        + (f"Latest fence: {ht['fence']:.1f} (n={ht['n']:,} hours)." if ht else "No fence yet.") + "</dd>"
        f"<dt>As of</dt><dd>Each quake and hour is judged once, against what was stored strictly before it. "
        f"An hour whose count changes later is judged again at its stored line. Alerts found while loading "
        f"history are recorded, not sent.</dd>"
        f"<dt>Retries</dt><dd>Up to {fetch.MAX_RETRIES} retries after the first try, waiting "
        f"{', '.join(str(fetch.BACKOFF_BASE_SECONDS * 2 ** i) for i in range(fetch.MAX_RETRIES))} s "
        f"(each scaled 0.5 to 1.5 times) on timeouts, HTTP 429 and 5xx; a {fetch.TIMEOUT_SECONDS:g} s timeout "
        f"per try.</dd>"
        "<dt>Schedule</dt><dd>Hourly, as a GitHub Actions workflow that runs the tests, the pipeline and the "
        "self-check, then publishes this page.</dd>"
        f"<dt>Storage</dt><dd>One SQLite file kept in the workflow cache between runs; rows older than "
        f"{store.HISTORY_DAYS} days are dropped.</dd></dl></details></section>")
    return "".join(parts)


def _finish(body, now, out_dir, summary, repo_attr):
    body.append(f'<footer><p>{CREDIT} (<a href="{USGS_PREFIX}earthquakes/feed/">feeds</a>, '
                f'<a href="{fetch.FEEDS["all_week"]}">the raw week feed</a>, public domain). '
                f'{LAND_CREDIT + "." if charts.land_path() else ""} Updated hourly. Page built {tm(now, "dt")}. '
                f'<a class="repo"{repo_attr}>Code and tests</a></p>'
                '<p><a href="report.csv">Every stored event as a CSV file</a></p>'
                f'<p class="byline">A portfolio project, built and run end to end by one developer.</p></footer>')
    desc = ("An hourly pipeline that pulls the USGS earthquake feed, stores each quake once, flags large "
            f"quakes and busy hours and rebuilds this page. Now: {summary}.")
    has_data = any('id="qdata"' in b for b in body)
    page = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{html.escape(TITLE)}</title>"
            f'<meta name="description" content="{html.escape(desc, quote=True)}">'
            f'<meta property="og:title" content="{html.escape(TITLE, quote=True)}">'
            f'<meta property="og:description" content="{html.escape(desc, quote=True)}">'
            '<meta property="og:type" content="website">'
            f"<style>{CSS}{explore.CSS}</style></head><body><div class=\"viz-root\">"
            + "".join(body) + f"</div><script>{JS}{chr(10) + explore.JS if has_data else ''}</script></body></html>")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "index.html"
    path.write_text(page, encoding="utf-8")
    return path
