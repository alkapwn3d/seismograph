"""A failed run posts an alert; `report` and build-site write a CSV of every stored event."""
import csv
import json

import requests
from conftest import FakeResp, FakeSession, feature
from test_site import NOW, seed
from test_workflows import load

from seismograph import cli, store

HOOK = "https://hook.test/secret-path"


class PostFails(FakeSession):
    def post(self, url, json=None, timeout=None):
        raise requests.ConnectionError("hook down " + url)


def failing(cls=FakeSession):
    return cls([requests.ConnectionError("feed down")] * 20)


def test_failed_run_posts_one_message_naming_run_and_error(tmp_path, monkeypatch):
    monkeypatch.setenv("SEISMOGRAPH_WEBHOOK_URL", HOOK)
    s = failing()
    assert cli.main(["run", "--db", str(tmp_path / "d.db")], session=s, sleep=lambda x: None) == 1
    assert len(s.posts) == 1 and s.posts[0][0] == HOOK
    text = s.posts[0][1]["text"]
    assert "run failed" in text and "feed down" in text


def test_failed_run_without_webhook_posts_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("SEISMOGRAPH_WEBHOOK_URL", raising=False)
    s = failing()
    assert cli.main(["run", "--db", str(tmp_path / "d.db")], session=s, sleep=lambda x: None) == 1
    assert s.posts == []


def test_failed_run_with_failing_webhook_still_exits_1_and_keeps_row(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SEISMOGRAPH_WEBHOOK_URL", HOOK)
    db = tmp_path / "d.db"
    s = failing(PostFails)
    assert cli.main(["run", "--db", str(db)], session=s, sleep=lambda x: None) == 1
    out = capsys.readouterr().out
    assert '"event": "run_failed"' in out and '"event": "alert_failed"' in out
    assert "secret-path" not in out  # the URL path is the secret: log the error type only
    row = store.connect(db).execute("select status, error from runs").fetchone()
    assert row[0] == "failed" and "feed down" in row[1]


def test_report_writes_every_event_newest_first(tmp_path):
    db, out = tmp_path / "d.db", tmp_path / "r.csv"
    c = seed(db)
    assert cli.main(["report", "--db", str(db), "--out", str(out)]) == 0
    rows = list(csv.reader(out.read_text().splitlines()))
    cols = [r[1] for r in c.execute("pragma table_info(events)")]
    assert rows[0] == cols
    n = c.execute("select count(*) from events").fetchone()[0]
    assert len(rows) - 1 == n
    times = [r[cols.index("time")] for r in rows[1:]]
    assert times == sorted(times, reverse=True)


def test_build_site_writes_report_csv_and_page_links_it(tmp_path):
    db, out = tmp_path / "d.db", tmp_path / "site"
    c = seed(db)
    assert cli.main(["build-site", "--db", str(db), "--out", str(out), "--now", NOW.isoformat()]) == 0
    n = c.execute("select count(*) from events").fetchone()[0]
    assert len((out / "report.csv").read_text().splitlines()) == n + 1
    assert '<a href="report.csv">' in (out / "index.html").read_text()


def test_pipeline_run_step_passes_webhook_secret():
    steps = load("pipeline.yml")["jobs"]["build"]["steps"]
    run = next(s for s in steps if "-m seismograph run" in s.get("run", ""))
    assert run["env"]["SEISMOGRAPH_WEBHOOK_URL"] == "${{ secrets.SEISMOGRAPH_WEBHOOK_URL }}"
