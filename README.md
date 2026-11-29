# seismograph
Polls the USGS earthquake feed hourly, stores events in SQLite, flags unusual events and busy hours, and publishes a dashboard.

[Live dashboard](https://alkapwn3d.github.io/seismograph/) · [![tests](https://github.com/alkapwn3d/seismograph/actions/workflows/pipeline.yml/badge.svg)](https://github.com/alkapwn3d/seismograph/actions/workflows/pipeline.yml)

Result: the first live run fetched 248 events from the `all_day` feed in 1 request; alerts start once 100 magnitudes and 24 hourly counts are stored.

## Parts
- `fetch.py` feed GET with retries and backoff; a failed fetch exits non-zero.
- `store.py` SQLite events, hours, runs, alerts; `run --prune` keeps 7 days.
- `detect.py` magnitude above the stored 99th percentile; hour count above Tukey's upper fence.
- `judge.py` judges each event once against strictly earlier stored magnitudes, and every complete hour not yet judged against the hours before it; stores the line used; `check` re-derives both from the stored rows.
- `alert.py` one alert per event and rule; optional Slack-compatible webhook (`SEISMOGRAPH_WEBHOOK_URL`).
- `cli.py` a failed run also posts to that webhook; a failed post is logged as `alert_failed` and the run still exits 1.
- `report` writes every stored event as CSV, newest first; `build-site` puts the same file on the page as `report.csv`.
- `site.py`, `charts.py` one static HTML page: status line and run strip, week sentence, map, alerts table with the hourly chart, largest quakes, how a run works, self-check result. Inline SVG, no outside asset.
- The latest-quakes list has World area (the UN M49 subregion, from `geo.py`), Country and Order (Newest, Largest) dropdowns and shows every match in a scroll box; the map has its own World area and Country pair, shows its matches in colour and the rest grey, wheel or pinch zooms it, hovering or tapping a dot opens a popup. The options come from the week's data and the view is in the link (`#area=South%20America&country=Chile&order=largest&marea=…&mcountry=…`). One JSON block in the page feeds all of it; without script the page shows the 5 newest quakes and the full map.
- `.github/workflows/pipeline.yml` tests, run, build, deploy to Pages every hour; state lives in the Actions cache. `keepalive.yml` re-enables the schedule monthly.

## Run it locally
```
pip install -e '.[dev]'
python -m seismograph run --db seismograph.db
python -m seismograph check --db seismograph.db
python -m seismograph build-site --db seismograph.db --out site
```
Open `site/index.html`.

## Tests
`python -m pytest -q` (0 network calls; sockets are blocked in tests).

## Data
Data: U.S. Geological Survey, https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php (public domain per USGS).

Coastlines: Natural Earth (public domain), 1:110m land, converted once into `src/seismograph/land.py`.

MIT license, see `LICENSE`.
