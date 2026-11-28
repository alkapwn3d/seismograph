# seismograph
Polls the USGS earthquake feed hourly, stores events in SQLite, flags unusual events and busy hours, and publishes a dashboard.

[Live dashboard](https://alkapwn3d.github.io/seismograph/) · [![tests](https://github.com/alkapwn3d/seismograph/actions/workflows/pipeline.yml/badge.svg)](https://github.com/alkapwn3d/seismograph/actions/workflows/pipeline.yml)

Result: the first live run fetched 248 events from the `all_day` feed in 1 request; alerts start once 100 magnitudes and 24 hourly counts are stored.

## Parts
- `fetch.py` feed GET with retries and backoff; a failed fetch exits non-zero.
- `store.py` SQLite events, runs, alerts; `run --prune` keeps 7 days.
- `detect.py` magnitude above the stored 99th percentile; hour count above Tukey's upper fence.
- `alert.py` one alert per event and rule; optional Slack-compatible webhook (`SEISMOGRAPH_WEBHOOK_URL`).
- `site.py` one static HTML page: stats, 7-day hourly chart, 5 largest events, alerts, recent runs, stale banner.
- `.github/workflows/pipeline.yml` tests, run, build, deploy to Pages every hour; state lives in the Actions cache. `keepalive.yml` re-enables the schedule monthly.

## Run it locally
```
pip install -e '.[dev]'
python -m seismograph run --db seismograph.db
python -m seismograph build-site --db seismograph.db --out site
```
Open `site/index.html`.

## Tests
`python -m pytest -q` (0 network calls; sockets are blocked in tests).

## Data
Data: U.S. Geological Survey, https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php (public domain per USGS).

MIT license, see `LICENSE`.
