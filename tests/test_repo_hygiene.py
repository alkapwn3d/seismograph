"""Repository checks: no internal text in public files, workflow hardening and cadence."""
import re
from pathlib import Path

from test_workflows import WF, load

ROOT = Path(__file__).parent.parent
# Built with a bracket in each word so this file does not match its own patterns.
INTERNAL = [r"oper[a]tor", r"the br[i]ef", r"data[v]iz", r"\bC(?:1[0-5]|[1-9])\b", r"\bP[12]\b",
            r"appro[v]ale", r"perfect rec[o]rd", r"deliver and h[a]ve", r"\bround [AB]\b", r"\bjev\b", r"Trin[i]ty",
            r"Upw[o]rk"]
SHA_PIN = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def public_files():
    files = [ROOT / "README.md", ROOT / "LICENSE", ROOT / "pyproject.toml", ROOT / ".gitignore"]
    for d in ("src", "tests", ".github"):
        files += [p for p in (ROOT / d).rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    return files


def test_no_internal_text():
    hits = [f"{p.relative_to(ROOT)}:{n}: {line.strip()[:60]}" for p in public_files()
            for n, line in enumerate(p.read_text(errors="ignore").splitlines(), 1)
            if any(re.search(rx, line, re.I if rx[0].islower() else 0) for rx in INTERNAL)]
    assert hits == []


def test_cache_save_step_has_if():
    steps = load("pipeline.yml")["jobs"]["build"]["steps"]
    for key in ("actions/cache/save", "-m seismograph build-site"):
        s = next(s for s in steps if key in s.get("uses", "") + s.get("run", ""))
        assert "!cancelled()" in s.get("if", "") and "steps.run.conclusion" in s["if"], key


def test_cron_is_hourly():
    cron = load("pipeline.yml")["on"]["schedule"][0]["cron"].split()
    assert cron[0].isdigit() and cron[1:] == ["*"] * 4
    kcron = load("keepalive.yml")["on"]["schedule"][0]["cron"].split()
    assert kcron[0].isdigit() and kcron[1].isdigit() and kcron[2].isdigit() and kcron[3:] == ["*", "*"]


def test_stale_banner_threshold_matches_cron():
    from seismograph import site
    assert site.SCHEDULE_INTERVAL.total_seconds() == 3600 and site.STALE_AFTER == 2 * site.SCHEDULE_INTERVAL


def test_deploy_job_holds_pages_permissions():
    d = load("pipeline.yml")
    assert "pages" not in d["permissions"] and "id-token" not in d["permissions"]
    assert d["jobs"]["deploy"]["permissions"] == {"pages": "write", "id-token": "write"}
    assert "permissions" not in d["jobs"]["build"] or "pages" not in d["jobs"]["build"]["permissions"]
    co = next(s for s in d["jobs"]["build"]["steps"] if "actions/checkout" in s.get("uses", ""))
    assert co["with"]["persist-credentials"] is False


def test_jobs_have_timeouts():
    for name in ("pipeline.yml", "keepalive.yml"):
        for job, body in load(name)["jobs"].items():
            assert isinstance(body.get("timeout-minutes"), int) and 0 < body["timeout-minutes"] <= 15, (name, job)


def test_every_action_is_pinned_to_a_sha():
    for p in WF.glob("*.yml"):
        for job in load(p.name)["jobs"].values():
            for s in job["steps"]:
                if "uses" in s:
                    assert SHA_PIN.match(s["uses"]), s["uses"]
