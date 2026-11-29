"""SQLite store. Times are UTC ISO 8601 with fixed width, so string order is time order."""
import csv
import sqlite3
from datetime import datetime, timedelta

SCHEMA = """
create table if not exists events (id text primary key, time text, updated text, mag real,
  place text, lon real, lat real, depth_km real, url text,
  judged text, judged_mag real, judged_thr real, judged_n integer);
create table if not exists runs (id integer primary key, started text, finished text, status text,
  fetched integer, new integer, updated integer, alerts integer, error text,
  covers_from text, hour text, hour_fence real, hour_n integer, attempts integer);
create table if not exists alerts (id integer primary key, created text, event_id text, rule text,
  value real, threshold real, n integer, source text, withdrawn text, withdrawn_value real,
  unique (event_id, rule));
create table if not exists hours (hour text primary key, count integer, fence real, n integer, judged text);
"""
# Basis: the feed publishes a 7-day file (all_week); keeping what it can restore keeps cold start and warm state alike.
HISTORY_DAYS = 7
# Columns added after the first release; connect() adds them to an older state file.
RUN_COLS_ADDED = (("covers_from", "text"), ("hour", "text"), ("hour_fence", "real"), ("hour_n", "integer"),
                  ("attempts", "integer"))
ALERT_COLS_ADDED = (("source", "text"), ("withdrawn", "text"), ("withdrawn_value", "real"))
EVENT_COLS_ADDED = (("judged", "text"), ("judged_mag", "real"), ("judged_thr", "real"), ("judged_n", "integer"))
COLS = ("id", "time", "updated", "mag", "place", "lon", "lat", "depth_km", "url")


def connect(path):
    c = sqlite3.connect(str(path))
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    for table, added in (("runs", RUN_COLS_ADDED), ("events", EVENT_COLS_ADDED), ("alerts", ALERT_COLS_ADDED)):
        have = {r[1] for r in c.execute(f"pragma table_info({table})")}
        for name, kind in added:
            if name not in have:
                c.execute(f"alter table {table} add column {name} {kind}")
    return c


def upsert_events(c, events):
    """Return (new, updated). One id counts once; the newest `updated` wins."""
    new = upd = 0
    for e in events:
        row = c.execute("select updated from events where id=?", (e["id"],)).fetchone()
        if row is None:
            new += 1
        elif e["updated"] > row["updated"]:
            upd += 1
        else:
            continue
        # An upsert keeps the judgment columns: a changed magnitude is re-judged by judge.py.
        c.execute(f"insert into events ({','.join(COLS)}) values ({','.join('?' * len(COLS))}) "
                  f"on conflict(id) do update set {','.join(f'{k}=excluded.{k}' for k in COLS[1:])}",
                  [e[k] for k in COLS])
    c.commit()
    return new, upd


def event_times(c):
    return [r[0] for r in c.execute("select time from events")]


def newest_event_time(c):
    """Time of the newest stored event as a datetime, or None for an empty store."""
    t = c.execute("select max(time) from events").fetchone()[0]
    return datetime.fromisoformat(t) if t else None


def record_run(c, started, finished, status, fetched=0, new=0, updated=0, alerts=0, error=None,
               covers_from=None, hour=None, hour_fence=None, hour_n=None, attempts=None):
    """covers_from: start of the span the feed returned. hour, hour_fence, hour_n: the hour this run
    judged, the fence it used (None under the minimum n) and the number of hours behind that fence."""
    c.execute("insert into runs (started, finished, status, fetched, new, updated, alerts, error, "
              "covers_from, hour, hour_fence, hour_n, attempts) values (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (started, finished, status, fetched, new, updated, alerts, error,
               covers_from, hour, hour_fence, hour_n, attempts))
    c.commit()


def covered_hours(c, start, n, cur, extra=()):
    """For n hourly buckets from `start`: True where an ok run saw the whole bucket (or, for the current
    hour `cur`, saw it from its start). A run saw a bucket when its feed span reached back to the bucket
    start and it started at or after the bucket end (capped at `cur`). `extra` holds (covers_from, started)
    pairs of a run not yet stored."""
    runs = [(datetime.fromisoformat(r[0]), datetime.fromisoformat(r[1])) for r in
            c.execute("select covers_from, started from runs where status='ok' and covers_from is not null")]
    runs += list(extra)
    out = []
    for i in range(n):
        h = start + timedelta(hours=i)
        need = min(h + timedelta(hours=1), cur)
        out.append(any(cf <= h and st >= need for cf, st in runs))
    return out


def prune(c, now):
    """Drop whole hours older than HISTORY_DAYS before `now`: events and judged hours before the hour
    that holds the cut, hour alerts with their hour, quake alerts with their event, runs by start time."""
    cut = now - timedelta(days=HISTORY_DAYS)
    floor = cut.replace(minute=0, second=0, microsecond=0)
    c.execute("delete from events where time < ?", (floor.isoformat(timespec="milliseconds"),))
    c.execute("delete from runs where started < ?", (cut.isoformat(timespec="seconds"),))
    c.execute("delete from hours where hour < ?", (floor.isoformat(),))
    c.execute("delete from alerts where event_id like 'hour:%' and substr(event_id, 6) < ?", (floor.isoformat(),))
    c.execute("delete from alerts where event_id not like 'hour:%' and event_id not in (select id from events)")
    c.commit()


def write_report(c, path):
    """Every stored event as CSV: the events table's columns in table order, newest first. Returns the row count."""
    cols = [r[1] for r in c.execute("pragma table_info(events)")]
    rows = c.execute(f"select {','.join(cols)} from events order by time desc, id").fetchall()
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(tuple(r) for r in rows)
    return len(rows)
