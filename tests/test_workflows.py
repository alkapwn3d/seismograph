"""Workflow files are checked as data: parsed YAML, step order, permissions, no commits."""
from pathlib import Path

import yaml

WF = Path(__file__).parent.parent / ".github" / "workflows"


def load(name):
    d = yaml.safe_load((WF / name).read_text())
    d["on"] = d.get("on", d.get(True))
    return d


def steps(job):
    return [s.get("uses", "") + " | " + s.get("run", "") for s in job["steps"]]


def idx(st, needle):
    return next(i for i, s in enumerate(st) if needle in s)


def test_pipeline_triggers_and_permissions():
    d = load("pipeline.yml")
    assert "push" in d["on"]
    cron = d["on"]["schedule"][0]["cron"].split()
    assert len(cron) == 5 and cron[1:] == ["*"] * 4  # hourly: one run per hour bucket
    perms = d["permissions"]
    assert perms.get("contents") == "read" and d["jobs"]["deploy"]["permissions"].get("pages") == "write"
    assert "write-all" not in str(perms) and "contents: write" not in str(perms)


def test_pipeline_step_order_and_state():
    d = load("pipeline.yml")
    st = steps(d["jobs"]["build"])
    order = [idx(st, k) for k in ("actions/checkout", "actions/setup-python", "pip install -e '.[dev]'",
                                  "pytest", "actions/cache/restore", "-m seismograph run",
                                  "-m seismograph build-site", "actions/cache/save",
                                  "actions/upload-pages-artifact")]
    assert order == sorted(order) and len(set(order)) == 9
    by = {s.get("uses", "").split("@")[0]: s for s in d["jobs"]["build"]["steps"]}
    r, sv = by["actions/cache/restore"], by["actions/cache/save"]
    assert r["with"]["path"] == sv["with"]["path"]
    assert r["with"]["restore-keys"].strip() in sv["with"]["key"]  # prefix of the save key
    assert "--prune" in st[idx(st, "-m seismograph run")]  # 7 days of history, bounded cache
    dep = d["jobs"]["deploy"]
    assert dep["needs"] == "build" and any("actions/deploy-pages" in s.get("uses", "") for s in dep["steps"])
    for s in d["jobs"]["build"]["steps"]:
        assert s.get("continue-on-error") in (None, False)  # a failed step fails the job


def test_keepalive_enables_workflow_without_commits():
    d = load("keepalive.yml")
    cron = d["on"]["schedule"][0]["cron"].split()
    assert cron[2] != "*" and cron[3] == "*" and cron[4] == "*"  # monthly
    assert d["permissions"] == {"actions": "write"}
    text = (WF / "keepalive.yml").read_text()
    assert "/enable" in text and "pipeline.yml" in text and "PUT" in text
    assert "git commit" not in text and "git push" not in text
