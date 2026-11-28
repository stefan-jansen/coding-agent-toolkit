"""backlog_review.py puts each open issue in its class, and apply changes only approved issues.

Integration tests (marker `github`) seed one sandbox issue per class with
`gh issue create`; staleness is seeded through a milestone whose due date has
passed, since the API cannot backdate an issue. Unit tests replay the GraphQL
pages recorded from those issues (tests/fixtures/backlog_recorded.json), which
also cover the 30-day rule by moving the clock. Record them again with
`BACKLOG_RECORD=tests/fixtures/backlog_recorded.json uv run pytest -m github`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

import backlog_review as br
import issue_hygiene as ih
import pytest
import sandbox as sb

SCRIPT = Path(br.__file__)
FIXTURE = Path(__file__).parent / "fixtures" / "backlog_recorded.json"
AC = "### Acceptance criteria\n\n- the change does what the title says\n"

# name -> (title, expected class, deviation from a complete issue). Seeded in this
# order, so the original has the lower number.
SEEDS = {
    "complete": ("Add retry to the webhook sender", "complete", {}),
    "missing": ("Rename the config loader", "missing-fields", {"assignee": None}),
    "stale": ("Document the release checklist", "stale", {"milestone": "past"}),
    "original": ("Export quarterly revenue report to CSV", "complete", {}),
    "duplicate": ("Export quarterly revenue summary to CSV", "likely-duplicate", {}),
    "bot-touched": ("Audit the dependency licences", "complete", {}),
    "label-touched": ("Profile the nightly import", "complete", {"labels": ()}),
}


# --------------------------------------------------------------------------- integration


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    tok = sb.token()
    sb.ensure_label("priority:p1")
    ms = {"current": f"backlog {tok} current", "past": f"backlog {tok} past"}
    ms_numbers = [
        sb.create_milestone(ms["current"], "2027-06-30"),
        sb.create_milestone(ms["past"], "2025-06-30"),
    ]
    numbers: dict[str, int] = {}
    try:
        for name, (title, _cls, spec) in SEEDS.items():
            numbers[name] = sb.gh_issue_create(
                f"{title} {tok}",
                AC,
                assignee=spec.get("assignee", sb.ASSIGNEE),
                labels=spec.get("labels", ("priority:p1",)),
                milestone=ms[spec.get("milestone", "current")],
            )
        # A person's label change some seconds after creation is activity.
        time.sleep(8)
        ih.rest(
            f"repos/{sb.REPO}/issues/{numbers['label-touched']}/labels",
            "POST",
            labels=["priority:p1"],
        )
        sb.bot_comment(numbers["bot-touched"])

        recorded: list[dict] = []
        real = ih.graphql

        def recording(query, **variables):
            data = real(query, **variables)
            recorded.append({"after": variables.get("after"), "data": data})
            return data

        ih.graphql = recording
        try:
            now = ih.now_utc()
            issues = ih.load(sb.REPO, None)
        finally:
            ih.graphql = real
        if os.environ.get("BACKLOG_RECORD"):
            seeds = {
                name: {"title": f"{title} {tok}", "class": cls, "number": numbers[name]}
                for name, (title, cls, _) in SEEDS.items()
            }
            payload = {"now": now, "seeds": seeds, "past_milestone": ms["past"], "pages": recorded}
            Path(os.environ["BACKLOG_RECORD"]).write_text(json.dumps(payload, indent=1) + "\n")

        out = tmp_path_factory.mktemp("backlog") / "report.md"
        md = subprocess.run(
            [sys.executable, str(SCRIPT), "report", "--repo", sb.REPO, "--out", str(out)],
            capture_output=True,
            text=True,
        )
        code, report = sb.run_json(
            [sys.executable, str(SCRIPT), "report", "--repo", sb.REPO, "--json"]
        )
        assert code == 0 and md.returncode == 0, md.stderr
        yield {
            "numbers": numbers,
            "milestones": ms,
            "report": report,
            "markdown": out.read_text(),
            "issues": issues,
        }
    finally:
        for n in numbers.values():
            sb.delete_issue(n)
        for m in ms_numbers:
            sb.delete_milestone(m)


def classes_of(entries: list[dict], numbers: dict[str, int]) -> dict[str, str]:
    by_number = {e["number"]: e for e in entries if e["repo"] == sb.REPO}
    return {name: by_number[n]["cls"] for name, n in numbers.items()}


@pytest.mark.github
def test_report_puts_each_seed_in_its_class(seeded):
    got = classes_of(seeded["report"]["issues"], seeded["numbers"])
    assert got == {name: cls for name, (_, cls, _) in SEEDS.items()}
    n = seeded["numbers"]
    dup = next(e for e in seeded["report"]["issues"] if e["number"] == n["duplicate"])
    assert dup["action"] == f"duplicate:{n['duplicate']}:{n['original']}"
    overdue = {m["title"] for m in seeded["report"]["overdue_milestones"]}
    assert seeded["milestones"]["past"] in overdue
    assert seeded["milestones"]["current"] not in overdue


@pytest.mark.github
def test_report_file_has_every_class_and_the_read_time(seeded):
    md = seeded["markdown"]
    for heading in (*br.CLASSES, "overdue milestones"):
        assert f"\n## {heading} (" in md
    assert f"Read {seeded['report']['read_at'][:10]}" in md
    for n in seeded["numbers"].values():
        assert f"{sb.REPO}#{n} " in md


@pytest.mark.github
def test_apply_closes_only_the_approved_duplicate(seeded):
    n = seeded["numbers"]
    action = f"duplicate:{n['duplicate']}:{n['original']}"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "apply", "--repo", sb.REPO, action],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    states = {name: sb.issue(num) for name, num in n.items()}
    assert {k for k, v in states.items() if v["state"] == "closed"} == {"duplicate"}
    assert states["duplicate"]["state_reason"] == "duplicate"
    comments = ih.rest_list(f"repos/{sb.REPO}/issues/{n['duplicate']}/comments")
    assert [c["body"] for c in comments] == [f"Duplicate of #{n['original']}"]

    # A batch naming an issue that is no longer open is refused as a whole.
    again = subprocess.run(
        [sys.executable, str(SCRIPT), "apply", "--repo", sb.REPO, f"close:{n['missing']}", action],
        capture_output=True,
        text=True,
    )
    assert again.returncode == 1
    assert f"#{n['duplicate']} is closed" in again.stderr
    assert sb.issue(n["missing"])["state"] == "open"


# --------------------------------------------------------------------------- unit (replay)


@pytest.fixture
def recorded(monkeypatch):
    rec = json.loads(FIXTURE.read_text())
    pages = {p["after"]: p["data"] for p in rec["pages"]}
    monkeypatch.setattr(ih, "graphql", lambda query, **v: pages[v.get("after")])
    issues = ih.load(sb.REPO, None)
    rec["issues"] = issues
    rec["by_name"] = {
        name: next(i for i in issues if i["number"] == s["number"])
        for name, s in rec["seeds"].items()
    }
    return rec


def classes_at(rec: dict, now) -> dict[str, str]:
    entries = br.classify(rec["issues"], now, sb.REPO)
    numbers = {name: s["number"] for name, s in rec["seeds"].items()}
    return classes_of(entries, numbers)


def test_replay_puts_each_seed_in_its_class(recorded):
    got = classes_at(recorded, br.parse_time(recorded["now"]))
    assert got == {name: s["class"] for name, s in recorded["seeds"].items()}


def timeline_times(issue: dict, bot: bool) -> list:
    return [
        br.parse_time(t["createdAt"])
        for t in issue["timelineItems"]["nodes"]
        if t.get("createdAt")
        and (t.get("author") or t.get("actor") or {}).get("__typename")
        == ("Bot" if bot else "User")
    ]


def test_bot_comment_is_not_activity(recorded):
    """Thirty days after the last human touch the issue is stale, though a bot commented later."""
    issue = recorded["by_name"]["bot-touched"]
    human = max(timeline_times(issue, bot=False) + [br.parse_time(issue["createdAt"])])
    bot = max(timeline_times(issue, bot=True))
    assert bot - human > timedelta(seconds=10)
    now = human + timedelta(days=30) + (bot - human) / 2
    assert classes_at(recorded, now)["bot-touched"] == "stale"


def test_label_change_is_activity(recorded):
    """A label added after creation restarts the 30 days."""
    issue = recorded["by_name"]["label-touched"]
    created = br.parse_time(issue["createdAt"])
    labelled = max(
        br.parse_time(t["createdAt"])
        for t in issue["timelineItems"]["nodes"]
        if t["__typename"] == "LabeledEvent"
    )
    assert labelled - created > timedelta(seconds=5)
    window = labelled - created
    assert classes_at(recorded, labelled + timedelta(days=30) - window / 2)["label-touched"] == (
        "complete"
    )
    assert classes_at(recorded, labelled + timedelta(days=30) + window)["label-touched"] == "stale"


def test_milestone_is_due_through_its_due_day(recorded):
    issue = recorded["by_name"]["stale"]
    due = br.parse_time(issue["milestone"]["dueOn"]).replace(hour=23, minute=59)
    assert classes_at(recorded, due)["stale"] != "stale"
    assert classes_at(recorded, due + timedelta(minutes=2))["stale"] == "stale"
    overdue = br.overdue_milestones(recorded["issues"], due + timedelta(minutes=2))
    assert recorded["past_milestone"] in {m["title"] for m in overdue}
