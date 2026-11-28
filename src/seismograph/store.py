"""SQLite store. Times are UTC ISO 8601 with fixed width, so string order is time order."""
import sqlite3
from datetime import datetime, timedelta

SCHEMA = """
create table if not exists events (id text primary key, time text, updated text, mag real,
  place text, lon real, lat real, depth_km real, url text);
create table if not exists runs (id integer primary key, started text, finished text, status text,
  fetched integer, new integer, updated integer, alerts integer, error text,
  covers_from text, hour text, hour_fence real, hour_n integer);
create table if not exists alerts (id integer primary key, created text, event_id text, rule text,
  value real, threshold real, n integer, unique (event_id, rule));
"""
# Basis: the feed publishes a 7-day file (all_week); keeping what it can restore keeps cold start and warm state alike.
HISTORY_DAYS = 7
# Columns added after the first release; connect() adds them to an older state file.
RUN_COLS_ADDED = (("covers_from", "text"), ("hour", "text"), ("hour_fence", "real"), ("hour_n", "integer"))
COLS = ("id", "time", "updated", "mag", "place", "lon", "lat", "depth_km", "url")


def connect(path):
    c = sqlite3.connect(str(path))
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    have = {r[1] for r in c.execute("pragma table_info(runs)")}
    for name, kind in RUN_COLS_ADDED:
        if name not in have:
            c.execute(f"alter table runs add column {name} {kind}")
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
        c.execute(f"insert or replace into events ({','.join(COLS)}) values ({','.join('?' * len(COLS))})",
                  [e[k] for k in COLS])
    c.commit()
    return new, upd


def magnitudes(c):
    return [r[0] for r in c.execute("select mag from events where mag is not null")]


def event_times(c):
    return [r[0] for r in c.execute("select time from events")]


def count_in_hour(c, start_iso, end_iso):
    return c.execute("select count(*) from events where time >= ? and time < ?",
                     (start_iso, end_iso)).fetchone()[0]


def newest_event_time(c):
    """Time of the newest stored event as a datetime, or None for an empty store."""
    t = c.execute("select max(time) from events").fetchone()[0]
    return datetime.fromisoformat(t) if t else None


def record_run(c, started, finished, status, fetched=0, new=0, updated=0, alerts=0, error=None,
               covers_from=None, hour=None, hour_fence=None, hour_n=None):
    """covers_from: start of the span the feed returned. hour, hour_fence, hour_n: the hour this run
    judged, the fence it used (None under the minimum n) and the number of hours behind that fence."""
    c.execute("insert into runs (started, finished, status, fetched, new, updated, alerts, error, "
              "covers_from, hour, hour_fence, hour_n) values (?,?,?,?,?,?,?,?,?,?,?,?)",
              (started, finished, status, fetched, new, updated, alerts, error,
               covers_from, hour, hour_fence, hour_n))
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
    """Drop events, runs and alerts older than HISTORY_DAYS before `now` (a UTC datetime)."""
    cut = now - timedelta(days=HISTORY_DAYS)
    c.execute("delete from events where time < ?", (cut.isoformat(timespec="milliseconds"),))
    c.execute("delete from runs where started < ?", (cut.isoformat(timespec="seconds"),))
    c.execute("delete from alerts where created < ?", (cut.isoformat(timespec="seconds"),))
    c.commit()
