"""Inline-SVG marks for the page: world map, hourly step chart, daily bars, run strip.

Geometry rules: lines 2 px so they stay visible when the SVG scales down, flagged-hour markers ringed in the
page color so they stand off the line, a hairline grid, the area fill a light wash so the line carries the
reading, and text in the text colors (never the series color) for contrast.
Hours no run saw are shaded as "no data", never drawn as 0.
"""
import html
import math
from datetime import datetime, timedelta

# Hourly chart geometry in viewBox units (the SVG scales to its container).
W, H = 840, 300
ML, MR, MT, MB = 40, 12, 18, 36
# Basis: gridlines a reader can count at a glance on a 246 px plot.
TARGET_TICKS = 4
# taste: flagged-hour marker radius, about 5 px at desktop width, so it reads beside a 2 px line.
DOT_R = 4.5

# Map: equirectangular, 1000 x 500 units = 360 x 180 degrees (2.78 units per degree east-west and north-south).
MAP_W, MAP_H = 1000, 500
# Basis: a 30-degree graticule is 12 x 6 cells, enough to read a latitude without clutter.
GRATICULE_DEG = 30
# Basis: USGS map convention, size grows with magnitude, one size per whole magnitude.
MAG_BINS = range(0, 9)
# Basis: readers compare dot areas, so area (not diameter) grows by one unit per whole magnitude:
# diameter = DOT_D0 * sqrt(bin + 1). taste: DOT_D0, a 3.4-unit dot (3 px at desktop width) for M 0 to 1.
DOT_D0 = 3.4
# Basis: the map hover title is for events a reader might look up; the USGS "significant" band starts near M 4.5.
HOVER_MIN_MAG = 4.5
# Basis: label text estimate, average glyph width of the 12-unit sans at this scale.
LABEL_FONT, GLYPH_W = 12, 6.4
LEGEND_MAGS = (2, 4, 6)

STATE_CLASS = {"ok": "s-ok", "failed": "s-bad", "none": "s-none", "before": "s-before"}


def land_path():
    """SVG path data for the land outline in the map's frame, from land.py when that module exists
    (a one-time conversion of a public-domain coastline file); an empty string draws nothing."""
    try:
        from .land import PATH
    except ImportError:
        return ""
    return PATH


def dot_d(mag):
    return DOT_D0 * math.sqrt(1 + max(0, min(int(math.floor(mag)), MAG_BINS[-1])))


def _xy(lon, lat):
    return (lon + 180) / 360 * MAP_W, (90 - lat) / 180 * MAP_H


def short_place(place):
    """'62 km NNW of Yelizovo, Russia' -> 'Yelizovo, Russia'."""
    p = place or "unknown place"
    return p.split(" of ", 1)[1] if " of " in p else p


def world_map(events, labelled, title_fn):
    """events: dicts with lon, lat, mag, place. labelled: the events to name (the largest few).
    title_fn(event) -> hover text, used above HOVER_MIN_MAG. Returns an <svg> string."""
    out = [f'<svg class="map" id="map" viewBox="0 0 {MAP_W} {MAP_H}" role="img" '
           f'aria-label="World map of the week\'s earthquakes, dot size by magnitude">']
    g = []
    for lon in range(-180, 181, GRATICULE_DEG):
        x = (lon + 180) / 360 * MAP_W
        g.append(f"M{x:g} 0V{MAP_H}")
    for lat in range(-90, 91, GRATICULE_DEG):
        if lat != 0:
            y = (90 - lat) / 180 * MAP_H
            g.append(f"M0 {y:g}H{MAP_W}")
    out.append(f'<path class="grat" d="{"".join(g)}"/><path class="grat eq" d="M0 {MAP_H / 2:g}H{MAP_W}"/>')
    land = land_path()
    if land:
        out.append(f'<path class="land" d="{land}"/>')
    # Dot centres are rounded to whole map units: about 0.9 px at a 1280 px page, under a quarter of the smallest dot (5 px).
    # One path per magnitude bin: a 0.1-unit round-capped segment is a dot (zero-length ones do not render everywhere), 14 bytes instead of a circle.
    by_bin = {b: [] for b in MAG_BINS}
    hover = []
    for e in events:
        if e["mag"] is None or e["lon"] is None or e["lat"] is None:
            continue
        x, y = _xy(e["lon"], e["lat"])
        if e["mag"] >= HOVER_MIN_MAG:
            hover.append((e, x, y))
        else:
            by_bin[max(0, min(int(math.floor(e["mag"])), MAG_BINS[-1]))].append(f"M{x:.0f} {y:.0f}h.1")
    for b in reversed(MAG_BINS):  # big first, so small dots stay visible on top
        if by_bin[b]:
            out.append(f'<path class="dots" stroke-width="{dot_d(b):.1f}" d="{"".join(by_bin[b])}"/>')
    if hover:
        out.append('<g class="dot">')
    for e, x, y in sorted(hover, key=lambda t: -t[0]["mag"]):
        out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{dot_d(e["mag"]) / 2:.1f}">'
                   f'<title>{title_fn(e)}</title></circle>')
    if hover:
        out.append("</g>")
    # Labels for the largest few: first free spot among right, left, above, below.
    placed = []
    pts = [(_xy(e["lon"], e["lat"]), e) for e in labelled if e["lon"] is not None]
    for (x, y), e in pts:
        placed.append((x - dot_d(e["mag"]) / 2, y - dot_d(e["mag"]) / 2, dot_d(e["mag"]), dot_d(e["mag"])))
    for (x, y), e in pts:
        text = f"M\u00a0{e['mag']:g} {short_place(e['place'])}"
        w, h, r = len(text) * GLYPH_W, LABEL_FONT, dot_d(e["mag"]) / 2
        cands = [(x + r + 4, y + 4, "start"), (x - r - 4 - w, y + 4, "start"),
                 (x - w / 2, y - r - 5, "start"), (x - w / 2, y + r + h + 2, "start")]
        pick = cands[0]
        for cx, cy, a in cands:
            box = (cx, cy - h, w, h)
            fits = 2 <= cx and cx + w <= MAP_W - 2 and cy - h >= 0 and cy <= MAP_H - 2
            if fits and not any(_hit(box, p) for p in placed):
                pick = (cx, cy, a)
                break
        cx, cy, a = pick
        placed.append((cx, cy - h, w, h))
        out.append(f'<text class="mlabel" x="{cx:.1f}" y="{cy:.1f}">{html.escape(text)}</text>')
    out.append('<g id="layer"></g></svg>')  # the page script draws the highlighted and faint dots here
    return "".join(out)


def _hit(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def size_legend():
    """Three dot sizes with their magnitudes, as one inline SVG."""
    parts, x = [], 6.0
    for m in LEGEND_MAGS:
        d = dot_d(m)
        parts.append(f'<circle class="dot" cx="{x + d / 2:.1f}" cy="10" r="{d / 2:.1f}"/>'
                     f'<text x="{x + d + 4:.1f}" y="14">M\u00a0{m}</text>')
        x += d + 42
    return f'<svg class="legend-dots" viewBox="0 0 {x:.0f} 20" aria-hidden="true">{"".join(parts)}</svg>'


def nice_top(maxv):
    """(step, top): a 1/2/5 x 10^k step giving about TARGET_TICKS gridlines, top >= maxv."""
    raw = max(maxv, 1) / TARGET_TICKS
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)
    return step, math.ceil(max(maxv, 1) / step) * step


def _runs(flags):
    """Consecutive True runs as (first, last) index pairs."""
    out, s = [], None
    for i, f in enumerate(flags + [False]):
        if f and s is None:
            s = i
        if not f and s is not None:
            out.append((s, i - 1))
            s = None
    return out


def _step(x, y, first, vals):
    """Step path through consecutive hours: one move, then a horizontal run and a vertical jump per hour."""
    d = [f"M{x(first):.1f} {y(vals[0]):.1f}"]
    for k, v in enumerate(vals):
        d.append(f"H{x(first + k + 1):.1f}")
        if k + 1 < len(vals):
            d.append(f"V{y(vals[k + 1]):.1f}")
    return "".join(d)


def hourly_chart(counts, seen, start, fences, flagged, fmt_hour):
    """Step area of hourly counts, the alert line per judged hour as a step line, dots on flagged hours.
    fences: list of float|None per hour (the fence that judged it). flagged: set of hour indexes.
    The last hour is the current, partial one. Returns (svg, keys) where keys names the states drawn."""
    n = len(counts)
    step, top = nice_top(max(counts + [f for f in fences if f is not None] + [1]))
    pw, ph = W - ML - MR, H - MT - MB
    bw = pw / n

    def y(v):
        return MT + ph - ph * v / top

    def x(i):
        return ML + i * bw

    complete = [seen[i] and i < n - 1 for i in range(n)]
    out = [f'<svg class="chart-h" id="chart" viewBox="0 0 {W} {H}" role="img" '
           f'aria-label="Earthquakes per hour over the last 7 days, with the alert line and flagged hours">']
    for k in range(int(top / step) + 1):
        v = k * step
        out.append(f'<line class="grid" x1="{ML}" x2="{W - MR}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                   f'<text class="ax" x="{ML - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v:,.0f}</text>')
    keys = []
    # shading: hours no run saw, and covered hours before any line existed
    nodata = [not seen[i] for i in range(n)]
    unj = [seen[i] and i < n - 1 and fences[i] is None for i in range(n)]
    for flags, cls, label, key in ((nodata, "nd", "no run saw these hours", "nd"),
                                   (unj, "nj", "no line yet", "nj")):
        for a, b in _runs(flags):
            out.append(f'<rect class="{cls}" x="{x(a):.1f}" y="{MT}" width="{(b - a + 1) * bw:.1f}" height="{ph}"/>')
            if (b - a + 1) * bw >= len(label) * 5.4:
                out.append(f'<text class="shade" x="{x(a) + 6:.1f}" y="{MT + 14}">{label}</text>')
            if key not in keys:
                keys.append(key)
    # step area + top line, one piece per run of complete hours
    for a, b in _runs(complete):
        d = _step(x, y, a, [counts[i] for i in range(a, b + 1)])
        out.append(f'<path class="area" d="M{x(a):.1f} {y(0):.1f}V{y(counts[a]):.1f}'
                   f'{d[d.index("H"):]}V{y(0):.1f}Z"/><path class="line" d="{d}"/>')
    # the current hour, not over yet: dashed outline
    if seen[n - 1]:
        out.append(f'<rect class="partial" x="{x(n - 1):.1f}" y="{y(counts[n - 1]):.1f}" width="{bw:.1f}" '
                   f'height="{ph * counts[n - 1] / top:.1f}"/>')
        keys.append("partial")
    # alert line: a step per judged hour at the fence that judged it
    have = [f is not None for f in fences]
    for a, b in _runs(have):
        out.append(f'<path class="thr" d="{_step(x, y, a, [fences[i] for i in range(a, b + 1)])}"/>')
    lab = _line_label_spot(counts, fences, n, bw, y)
    if lab:
        out.append(f'<text class="thrl" x="{lab[0]:.1f}" y="{lab[1]:.1f}">alert line</text>')
    for i in sorted(flagged):
        out.append(f'<circle class="fl" cx="{x(i) + bw / 2:.1f}" cy="{y(counts[i]):.1f}" r="{DOT_R}"/>')
    # day labels at UTC midnights
    for i in range(n):
        t = start + timedelta(hours=i)
        if t.hour == 0:
            label = f"{t:%a} {t.day}"
            out.append(f'<line class="grid" x1="{x(i):.1f}" x2="{x(i):.1f}" y1="{MT + ph}" y2="{MT + ph + 4}"/>')
            # same 5.4 units per character as the shade labels: a label that would run past the plot is cut
            if x(i) + 3 + len(label) * 5.4 <= x(n):
                out.append(f'<text class="ax" x="{x(i) + 3:.1f}" y="{H - 16}">{label}</text>')
    # hover titles: one transparent hit rect per hour
    for i in range(n):
        out.append(f'<rect class="h" x="{x(i):.1f}" y="{MT}" width="{bw:.1f}" height="{ph}">'
                   f'<title>{fmt_hour(i)}</title></rect>')
    out.append("</svg>")
    return "".join(out), keys


def _line_label_spot(counts, fences, n, bw, y, width=70):
    """(x, y) for the 'alert line' label: above the line where every hour in the span stays under it."""
    span = max(2, int(width / bw) + 1)
    best = None
    for i in range(0, n - span):
        win = range(i, i + span)
        if any(fences[j] is None or counts[j] > fences[j] for j in win):
            continue
        clear = min(fences[j] - counts[j] for j in win)  # roomier is better
        top_y = min(y(fences[j]) for j in win)
        if top_y < MT + 22:
            continue
        if best is None or clear > best[0]:
            best = (clear, ML + i * bw + 4, top_y - 6)
    return best[1:] if best else None


def daily_chart(counts, seen, start, fmt_day_tip):
    """Phone view: one bar per UTC day, the sum of hours a run saw. Days not fully seen draw lighter."""
    n = len(counts)
    days = []  # [label, total, partial]
    for i in range(n):
        t = start + timedelta(hours=i)
        if not days or t.hour == 0:
            first_day = not days
            days.append([f"{t:%a} {t.day}", 0, first_day and t.hour != 0, t])
        if seen[i]:
            days[-1][1] += counts[i]
        else:
            days[-1][2] = True
    days[-1][2] = True  # today is not over
    w, h, ml, mb, mt = 360, 210, 8, 24, 22
    top = max(d[1] for d in days) or 1
    slot = (w - 2 * ml) / len(days)
    bar = min(24, slot * 0.6)  # taste: bars stay narrower than their slot so the gaps read as days
    out = [f'<svg class="chart-d" viewBox="0 0 {w} {h}" role="img" aria-label="Earthquakes per day, last 7 days">'
           f'<line class="grid" x1="{ml}" x2="{w - ml}" y1="{h - mb}" y2="{h - mb}"/>']
    for k, (lab, tot, part, t) in enumerate(days):
        bh = (h - mb - mt) * tot / top
        cx = ml + slot * (k + 0.5)
        out.append(f'<rect class="{"bar part" if part else "bar"}" x="{cx - bar / 2:.1f}" y="{h - mb - bh:.1f}" '
                   f'width="{bar:.1f}" height="{bh:.1f}"><title>{fmt_day_tip(t, tot, part)}</title></rect>'
                   f'<text class="val" x="{cx:.1f}" y="{h - mb - bh - 5:.1f}" text-anchor="middle">{tot:,}</text>'
                   f'<text class="ax" x="{cx:.1f}" y="{h - 7}" text-anchor="middle">{lab}</text>')
    out.append("</svg>")
    return "".join(out), any(d[2] for d in days)


def run_strip(cells, titles):
    """cells: list of state keys ('ok','failed','none','before') per hour, oldest first."""
    n = len(cells)
    cw = 5.0
    out = [f'<svg class="strip" viewBox="0 0 {n * cw:g} 22" role="img" '
           f'aria-label="One cell per hour for 7 days: run ok, run failed, no run">']
    for i, s in enumerate(cells):
        if s == "before":
            continue
        cls = STATE_CLASS[s]
        hgt = {"ok": 12, "failed": 20, "none": 12}[s]  # failed is taller too: not color alone
        out.append(f'<rect class="{cls}" x="{i * cw + 0.5:g}" y="{22 - hgt}" width="{cw - 1:g}" height="{hgt}">'
                   f'<title>{titles[i]}</title></rect>')
    out.append("</svg>")
    return "".join(out)


def run_cells(c, now, hours=7 * 24):
    """Per hour from now-hours to the current hour: 'ok' (an ok run started in it), 'failed' (only failed
    runs), 'none', or 'before' (earlier than the first stored run). The current hour with no run yet is
    not yet missed, so it is left out ('before' draws nothing)."""
    cur = now.replace(minute=0, second=0, microsecond=0)
    start = cur - timedelta(hours=hours - 1)
    rows = c.execute("select started, status from runs where started >= ?",
                     ((start).isoformat(timespec="seconds"),)).fetchall()
    first = c.execute("select min(started) from runs").fetchone()[0]
    first_h = None
    if first:
        first_h = datetime.fromisoformat(first).replace(minute=0, second=0, microsecond=0)
    ok, bad = set(), set()
    for r in rows:
        h = datetime.fromisoformat(r["started"]).replace(minute=0, second=0, microsecond=0)
        (ok if r["status"] == "ok" else bad).add(h)
    cells = []
    for i in range(hours):
        h = start + timedelta(hours=i)
        if first_h is None or h < first_h or (h == cur and h not in ok and h not in bad):
            cells.append("before")
        elif h in ok:
            cells.append("ok")
        elif h in bad:
            cells.append("failed")
        else:
            cells.append("none")
    return cells, start
