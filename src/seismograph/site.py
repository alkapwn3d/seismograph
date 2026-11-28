"""Static dashboard: one index.html, inline CSS and SVG, no outside asset.

Chart colours: blue for counts, orange for the alert line, each with a light and a dark variant.
Hours no run saw draw as "no data", never as 0. All printed times are UTC with the zone shown.
"""
import html
import math
from datetime import datetime, timedelta, timezone

from . import detect, store

# Basis: the workflow schedule is hourly because the hour rule judges hourly buckets (one run per bucket).
SCHEDULE_INTERVAL = timedelta(hours=1)
# Basis: one missed run is tolerated; two intervals without an ok run is stale.
STALE_AFTER = 2 * SCHEDULE_INTERVAL
# Basis: a display choice; five rows fit above the fold.
TOP_N = 5
# Basis: one day of hourly runs.
RECENT_RUNS = 24
# Basis: gridlines a reader can count at a glance on a 220 px plot.
TARGET_TICKS = 4
# Chart geometry in viewBox units (the SVG scales to its container).
# Each bar fills this share of its hour slot, centred.
BAR_FILL = 0.8
W, H = 840, 280
ML, MR, MT, MB = 40, 12, 14, 34
CREDIT = "Data: U.S. Geological Survey"
USGS_PREFIX = "https://earthquake.usgs.gov/"
# What a reader sees for each rule key; the key itself stays on the row as data-rule.
RULE_LABELS = {"mag_above_p99": "Large quake", "hour_count_high": "Busy hour"}

CSS = """
.viz-root{color-scheme:light;--surface-1:#fcfcfb;--text-primary:#0b0b0b;--text-secondary:#52514e;
--series-1:#2a78d6;--series-2:#eb6834;--hair:#d8d7d2}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;
--surface-1:#1a1a19;--text-primary:#f0efec;--text-secondary:#c3c2b7;--series-1:#3987e5;--series-2:#d95926;--hair:#383835}}
:root[data-theme="dark"] .viz-root{color-scheme:dark;--surface-1:#1a1a19;--text-primary:#f0efec;
--text-secondary:#c3c2b7;--series-1:#3987e5;--series-2:#d95926;--hair:#383835}
body{margin:0;background:var(--surface-1)}
.viz-root{background:var(--surface-1);color:var(--text-primary);font:15px/1.5 system-ui,sans-serif;
max-width:880px;margin:0 auto;padding:16px}
h1{font-size:1.4rem;margin:0 0 4px}h2{font-size:1.05rem;margin:28px 0 8px}
.sub,.note,small{color:var(--text-secondary)}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:16px 0}
.stat{border:1px solid var(--hair);border-radius:6px;padding:8px 10px}
.stat b{display:block;font-size:1.3rem}.stat span{color:var(--text-secondary);font-size:.85rem}
.banner{border:2px solid var(--series-2);border-radius:6px;padding:8px 12px;margin:12px 0;font-weight:600}
[hidden]{display:none!important}
svg{width:100%;height:auto;display:block}
svg text{fill:var(--text-secondary);font-size:11px}
.grid{stroke:var(--hair);stroke-width:1}
.nd{fill:var(--hair);fill-opacity:.35}
.b{fill:var(--series-1)}.b.partial{fill-opacity:.45;stroke:var(--series-1);stroke-dasharray:3 2}
.h{fill:transparent}.thr{stroke:var(--series-2);stroke-width:2;stroke-dasharray:6 4}
svg text.thrl{fill:var(--series-2);font-weight:600;paint-order:stroke;stroke:var(--surface-1);stroke-width:3px;stroke-linejoin:round}
#tip{position:absolute;background:var(--text-primary);color:var(--surface-1);padding:3px 8px;border-radius:4px;
font-size:12px;pointer-events:none}
table{border-collapse:collapse;width:100%;font-size:.88rem}
td,th{text-align:left;padding:3px 8px;border-bottom:1px solid var(--hair)}
a{color:var(--series-1)}ul{padding-left:20px}
"""

JS = """(function(){var t=document.getElementById('tip'),c=document.getElementById('chart');
if(c){c.addEventListener('mousemove',function(e){var d=e.target.dataset;if(d&&d.t){t.textContent=d.t;
t.hidden=false;t.style.left=(e.pageX+12)+'px';t.style.top=(e.pageY+12)+'px'}else{t.hidden=true}});
c.addEventListener('mouseleave',function(){t.hidden=true})}
var b=document.getElementById('stale'),lo=b&&Date.parse(b.dataset.lastOk);
if(lo&&Date.now()-lo>Number(b.dataset.maxAgeMs)){b.hidden=false}})();"""


def fmt(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def age_text(delta):
    mins = max(int(delta.total_seconds() // 60), 0)
    return f"{mins} min ago" if mins < 60 else f"{mins // 60} h {mins % 60} min ago"


def _dt(s):
    return datetime.fromisoformat(s)


def _plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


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


def busiest(counts, seen):
    """(index, ties) of the largest count among seen hours (first one on a tie), ties = other hours with it."""
    idx = [i for i, ok in enumerate(seen) if ok]
    if not idx:
        return None, 0
    best = max(idx, key=counts.__getitem__)
    return best, sum(1 for i in idx if counts[i] == counts[best]) - 1


def nice_top(maxv):
    """(step, top): a 1/2/5 x 10^k step giving about TARGET_TICKS gridlines, top >= maxv."""
    raw = max(maxv, 1) / TARGET_TICKS
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)
    return step, math.ceil(max(maxv, 1) / step) * step


def chart(counts, seen, start, fence, n_hist):
    n = len(counts)
    step, top = nice_top(max(counts + [fence or 0]))
    pw, ph = W - ML - MR, H - MT - MB
    bw = pw / n

    def y(v):
        return MT + ph - ph * v / top

    out = [f'<svg id="chart" viewBox="0 0 {W} {H}" role="img" aria-label="Events per UTC hour, last 7 days">']
    for k in range(int(top / step) + 1):
        v = k * step
        out.append(f'<line class="grid" x1="{ML}" x2="{W - MR}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                   f'<text x="{ML - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v:g}</text>')
    for i, v in enumerate(counts):
        t0 = start + timedelta(hours=i)
        partial = i == n - 1
        x = ML + i * bw
        h = ph * v / top
        cls = "b partial" if partial else "b"
        if seen[i]:
            tip = f"{fmt(t0)}: {_plural(v, 'event')}" + (" (partial hour)" if partial else "")
            out.append(f'<rect class="{cls}" x="{x + bw * (1 - BAR_FILL) / 2:.1f}" y="{y(v):.1f}" '
                       f'width="{bw * BAR_FILL:.1f}" height="{h:.1f}"/>'.replace('height="0.0"', 'height="0"'))
        else:
            tip = f"{fmt(t0)}: no data"
            out.append(f'<rect class="nd" x="{x:.1f}" y="{MT}" width="{bw:.1f}" height="{ph}"/>')
        out.append(f'<rect class="h" x="{x:.1f}" y="{MT}" width="{bw:.1f}" height="{ph}" data-t="{tip}"/>')
        if t0.hour == 0:
            out.append(f'<text x="{x:.1f}" y="{H - 16}">{t0:%m-%d}</text>')
    if fence is not None:
        out.append(f'<line class="thr" x1="{ML}" x2="{W - MR}" y1="{y(fence):.1f}" y2="{y(fence):.1f}"/>'
                   f'<text class="thrl" x="{ML + 4}" y="{y(fence) - 4:.1f}">hour rule: alert above '
                   f'{fence:.1f} (n={n_hist} hours)</text>')
    out.append(f'<text x="{ML}" y="{H - 2}">UTC; last bar is the current hour (partial)</text></svg>')
    return "".join(out)


def _judged_run(c):
    """The newest ok run: its stored fence and the number of hours behind it (None if it judged nothing)."""
    return c.execute("select hour_fence, hour_n from runs where status='ok' and hour_n is not null "
                     "order by started desc, id desc limit 1").fetchone()


def _link(text, url):
    t = html.escape(text or "unknown place")
    if url and url.startswith(USGS_PREFIX):
        return f'<a href="{html.escape(url, quote=True)}">{t}</a>'
    return t


def _alert_where(a):
    """The event link, or for an hour alert the hour it judged, in words."""
    if a["place"]:
        return _link(a["place"], a["url"])
    if a["event_id"].startswith("hour:"):
        return f"the {fmt(_dt(a['event_id'][5:]))} hour"
    return html.escape(a["event_id"])


def _alert_text(a):
    if a["rule"] == "mag_above_p99":
        return (f"magnitude {a['value']:g} above the 99th percentile {a['threshold']:g} "
                f"(n={a['n']} stored magnitudes)")
    return f"{a['value']:g} events above the fence {a['threshold']:.1f} (n={a['n']} hours)"


def build_site(db, out_dir, now):
    from pathlib import Path
    c = store.connect(db)
    e = html.escape
    n_events = c.execute("select count(*) from events").fetchone()[0]
    runs = c.execute("select * from runs order by started desc, id desc limit ?", (RECENT_RUNS,)).fetchall()
    last_ok = c.execute("select max(finished) from runs where status='ok'").fetchone()[0]
    cut = (now - timedelta(days=store.HISTORY_DAYS)).isoformat(timespec="seconds")
    alerts = c.execute("select a.*, ev.place, ev.url from alerts a left join events ev on ev.id=a.event_id "
                       "where a.created >= ? order by a.created desc, a.id desc", (cut,)).fetchall()
    no_data = not runs and not n_events
    body = []
    # stale banner: hidden when fresh, the inline script reveals it once the page itself is old.
    if last_ok:
        ok_dt = _dt(last_ok)
        stale = now - ok_dt > STALE_AFTER
        txt = (f"Data may be stale: last successful run {fmt(ok_dt)} ({age_text(now - ok_dt)}). "
               if stale else f"Data may be stale: last successful run {fmt(ok_dt)}. ")
        body.append(f'<div id="stale"{"" if stale else " hidden"} class="banner" data-last-ok="{e(last_ok)}" '
                    f'data-max-age-ms="{int(STALE_AFTER.total_seconds() * 1000)}">{txt}'
                    f'The hourly schedule may have stopped.</div>')
    elif not no_data:
        body.append('<div id="stale" class="banner">No successful run yet.</div>')
    body.append("<h1>Seismograph</h1><p class='sub'>USGS earthquake feed, polled hourly. "
                "Times are UTC.</p>")
    if no_data:
        body.append("<p>No data yet: the first run has not stored anything.</p>")
    else:
        counts, start = hourly_series(c, now)
        seen = store.covered_hours(c, start, len(counts), now.replace(minute=0, second=0, microsecond=0)) \
            if counts else []
        top = c.execute("select * from events where mag is not null order by mag desc, time desc, id limit ?",
                        (TOP_N,)).fetchall()
        best, ties = busiest(counts, seen)
        n_alerts = len(alerts)
        stats = [(f"{n_events}", "events stored"), (f"{n_alerts}", "alert in 7 days" if n_alerts == 1 else "alerts in 7 days")]
        stats.append((fmt(_dt(last_ok)) if last_ok else "never",
                      f"last updated ({age_text(now - _dt(last_ok))})" if last_ok else "last updated"))
        if best is not None:
            partial = " (partial hour)" if best == len(counts) - 1 else ""
            tie = f", tied with {_plural(ties, 'other hour')}" if ties else ""
            stats.append((_plural(counts[best], "event"),
                          f"Busiest hour: {fmt(start + timedelta(hours=best))}{partial}{tie}"))
        if top:
            stats.append((f"M {top[0]['mag']:g}", f"largest: {e(top[0]['place'] or 'unknown place')}"))
        body.append('<div class="stats">' + "".join(f'<div class="stat"><b>{v}</b><span>{k}</span></div>'
                                                      for v, k in stats) + "</div>")
        if counts:
            judged = _judged_run(c)  # the fence and its n come from the run that judged, not from the page
            fence, n_hist = (judged["hour_fence"], judged["hour_n"]) if judged else (None, None)
            body.append("<h2>Events per hour, last 7 days</h2>")
            body.append(chart(counts, seen, start, fence, n_hist))
            if judged and fence is None:
                body.append(f"<p class='note'>The hour-rule line appears after {detect.MIN_N_HOURS} hours "
                            f"of history ({n_hist} so far).</p>")
            body.append('<p class="note">Bars start at the first stored event. Dashed blue = the current, '
                        'partial hour. Grey = no run saw that hour.</p><div id="tip" hidden></div>')
            rows = "".join(f"<tr><td>{fmt(start + timedelta(hours=i))}</td><td>{v if seen[i] else 'no data'}</td></tr>"
                           for i, v in enumerate(counts))
            body.append(f"<details><summary>Table view</summary><table><tr><th>Hour</th><th>Events</th></tr>"
                        f"{rows}</table></details>")
        body.append(f'<section id="top5"><h2>{TOP_N} largest events</h2><ul>' + "".join(
            f"<li>M {r['mag']:g} {_link(r['place'], r['url'])} <small>{fmt(_dt(r['time']))}</small></li>"
            for r in top) + "</ul></section>")
        body.append('<section id="alerts"><h2>Alerts, last 7 days</h2>')
        if alerts:
            body.append("<ul>" + "".join(
                f"<li data-rule=\"{e(a['rule'])}\"><b>{e(RULE_LABELS.get(a['rule'], a['rule']))}</b>: "
                f"{e(_alert_text(a))} - {_alert_where(a)}"
                + f" <small>{fmt(_dt(a['created']))}</small></li>" for a in alerts) + "</ul>")
        else:
            body.append("<p>No alerts in the last 7 days.</p>")
        body.append("</section>")
        body.append('<section id="runs"><h2>Recent runs</h2><table><tr><th>Finished</th><th>Status</th>'
                    '<th>Fetched</th><th>New</th><th>Alerts</th><th>Error</th></tr>' + "".join(
                        f"<tr><td>{fmt(_dt(r['finished']))}</td><td>{e(r['status'])}</td><td>{r['fetched']}</td>"
                        f"<td>{r['new']}</td><td>{r['alerts']}</td><td>{e(r['error'] or '')}</td></tr>"
                        for r in runs) + "</table></section>")
    body.append(f'<p class="note">{CREDIT} (<a href="{USGS_PREFIX}earthquakes/feed/">feed</a>). '
                f"Page built {fmt(now)}.</p>")
    page = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>Seismograph</title><style>{CSS}</style></head><body><div class=\"viz-root\">"
            + "".join(body) + f"</div><script>{JS}</script></body></html>")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "index.html"
    path.write_text(page, encoding="utf-8")
    return path
