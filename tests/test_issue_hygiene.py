"""issue_hygiene.py reports exactly the missing required field of each open issue.

Integration tests (marker `github`) file one issue per missing field in the
sandbox repo with `gh issue create`. Unit tests replay the GraphQL pages
recorded from those issues (tests/fixtures/hygiene_recorded.json); record them
again with `HYGIENE_RECORD=tests/fixtures/hygiene_recorded.json uv run pytest -m github`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import issue_hygiene as ih
import pytest
import sandbox as sb

SCRIPT = Path(ih.__file__)
FIXTURE = Path(__file__).parent / "fixtures" / "hygiene_recorded.json"
AC = "### Acceptance criteria\n\n- the change does what the title says\n"
EMPTY_AC = "### Acceptance criteria\n\n<!-- fill in -->\n\n### Notes\n\nwritten later\n"

# name -> (expected fields, issue spec). Each broken issue differs from a
# complete one in exactly one field.
SEEDS = {
    "parent-complete": (set(), dict(body="Objective.\n\n" + AC)),
    "child-complete": (set(), dict(body=ih.PLAN_MARKER + "\n\n" + AC, parent=True)),
    # An assignee is not required (Stefan 12-07): an issue without one is complete.
    "no-assignee": (set(), dict(body=AC, assignee=None)),
    "no-priority": ({"priority"}, dict(body=AC, labels=())),
    "two-priorities": ({"priority"}, dict(body=AC, labels=("priority:p1", "priority:p2"))),
    # A one-PR issue needs no milestone; a plan sub-issue does.
    "standalone-no-milestone": (set(), dict(body=AC, milestone=None)),
    "no-milestone": (
        {"milestone"},
        dict(body=ih.PLAN_MARKER + "\n\n" + AC, parent=True, milestone=None),
    ),
    "no-due-date": ({"milestone-due-date"}, dict(body=AC, milestone="nodue")),
    # A plan issue in a milestone needs no parent issue: the milestone and the Project
    # carry the plan. Before 1.11.0 this issue was reported as missing a parent.
    "plan-issue-without-parent": (set(), dict(body=ih.PLAN_MARKER + "\n\n" + AC)),
    "empty-acceptance": ({"acceptance-criteria"}, dict(body=EMPTY_AC)),
}


def by_number(violations: list[dict]) -> dict[int, set[str]]:
    out: dict[int, set[str]] = {}
    for v in violations:
        out.setdefault(v["number"], set()).add(v["field"])
    return out


def expected_by_number(numbers: dict[str, int]) -> dict[int, set[str]]:
    return {numbers[name]: fields for name, (fields, _) in SEEDS.items() if fields}


# --------------------------------------------------------------------------- integration


@pytest.fixture(scope="module")
def seeded():
    tok = sb.token()
    for label in ("priority:p1", "priority:p2"):
        sb.ensure_label(label)
    ms = {
        "complete": f"hygiene {tok} complete",
        "broken": f"hygiene {tok} broken",
        "nodue": f"hygiene {tok} no due date",
    }
    ms_numbers = [
        sb.create_milestone(ms["complete"], "2027-01-15"),
        sb.create_milestone(ms["broken"], "2027-01-15"),
        sb.create_milestone(ms["nodue"], None),
    ]
    numbers: dict[str, int] = {}
    try:
        for name, (_fields, spec) in SEEDS.items():
            default_ms = "complete" if name.endswith("complete") else "broken"
            milestone_key = spec.get("milestone", default_ms)
            numbers[name] = sb.gh_issue_create(
                f"[{tok}] hygiene probe {name}",
                spec["body"],
                assignee=spec.get("assignee", sb.ASSIGNEE),
                labels=spec.get("labels", ("priority:p1",)),
                milestone=ms[milestone_key] if milestone_key else None,
            )
        for name, (_fields, spec) in SEEDS.items():
            if spec.get("parent"):
                sb.add_sub_issue(numbers["parent-complete"], numbers[name])
        closed = sb.gh_issue_create(f"[{tok}] hygiene probe closed", "no fields at all")
        sb.ih.rest(f"repos/{sb.REPO}/issues/{closed}", "PATCH", state="closed")
        numbers["closed"] = closed
        project = sb.project_number()
        assert project, f"sandbox Project '{sb.PROJECT_TITLE}' is missing"
        for n in numbers.values():
            sb.add_to_project(project, n)
        yield {"numbers": numbers, "milestones": ms, "project": project, "token": tok}
    finally:
        for n in numbers.values():
            sb.delete_issue(n)
        for m in ms_numbers:
            sb.delete_milestone(m)


def run_cli(*args: str) -> tuple[int, dict]:
    return sb.run_json([sys.executable, str(SCRIPT), *args, "--json"])


@pytest.mark.github
def test_repo_reports_exactly_the_missing_field(seeded):
    code, out = run_cli("--repo", sb.REPO)
    mine = set(seeded["numbers"].values())
    got = {n: f for n, f in by_number(out["violations"]).items() if n in mine}
    assert got == expected_by_number(seeded["numbers"])
    assert code == 1


@pytest.mark.github
def test_complete_issues_pass(seeded):
    code, out = run_cli("--repo", sb.REPO, "--milestone", seeded["milestones"]["complete"])
    assert out["issues_checked"] == 2
    assert out["violations"] == []
    assert code == 0


@pytest.mark.github
def test_project_scope_skips_closed_and_pages(seeded, monkeypatch):
    """Project scope, two items per page, so the pagination loop must run."""
    recorded: dict[str, list] = {"repo": [], "project": []}
    real = ih.graphql

    def recording(query, **variables):
        data = real(query, **variables)
        kind = "project" if "projectV2" in query else "repo"
        recorded[kind].append({"after": variables.get("after"), "data": data})
        return data

    monkeypatch.setattr(ih, "PAGE_SIZE", 2)
    monkeypatch.setattr(ih, "graphql", recording)
    mine = set(seeded["numbers"].values())
    expected = expected_by_number(seeded["numbers"])

    repo_issues = [i for i in ih.load(sb.REPO, None) if i["number"] in mine]
    assert {n: f for n, f in by_number(ih.check(repo_issues)).items()} == expected

    proj = f"{sb.OWNER}/{seeded['project']}"
    proj_issues = [i for i in ih.load(None, proj) if i["number"] in mine]
    assert seeded["numbers"]["closed"] not in {i["number"] for i in proj_issues}
    assert by_number(ih.check(proj_issues)) == expected

    if os.environ.get("HYGIENE_RECORD"):
        seeds = {
            f"[{seeded['token']}] hygiene probe {name}": sorted(fields)
            for name, (fields, _) in SEEDS.items()
        }
        recorded["seeds"] = seeds
        recorded["closed_title"] = f"[{seeded['token']}] hygiene probe closed"
        Path(os.environ["HYGIENE_RECORD"]).write_text(json.dumps(recorded, indent=1) + "\n")


# --------------------------------------------------------------------------- unit (replay)


@pytest.fixture
def replay(monkeypatch):
    rec = json.loads(FIXTURE.read_text())

    def install(kind: str):
        pages = {p["after"]: p["data"] for p in rec[kind]}

        def fake(query, **variables):
            return pages[variables.get("after")]

        monkeypatch.setattr(ih, "graphql", fake)
        return rec

    return install


def _repo_result(replay):
    rec = replay("repo")
    issues = ih.load("stefan-jansen/workflow-sandbox", None)
    titles = {i["number"]: i["title"] for i in issues}
    got = {titles[n]: f for n, f in by_number(ih.check(issues)).items()}
    return rec, issues, got


@pytest.mark.parametrize("name", [n for n, (f, _) in SEEDS.items() if f])
def test_replay_reports_each_missing_field(replay, name):
    rec, _, got = _repo_result(replay)
    title = next(t for t in rec["seeds"] if t.endswith(f"probe {name}"))
    assert got.get(title) == set(rec["seeds"][title])


def test_replay_complete_issues_report_nothing(replay):
    rec, issues, got = _repo_result(replay)
    complete = [t for t, f in rec["seeds"].items() if not f]
    # parent, child, a one-PR issue without a milestone, a plan issue without a parent,
    # and one without an assignee
    assert len(complete) == 5
    for title in complete:
        assert title in {i["title"] for i in issues}
        assert title not in got


def test_replay_reads_every_page(replay):
    rec, issues, _ = _repo_result(replay)
    assert len(rec["repo"]) > 1
    assert {t for t in rec["seeds"]} <= {i["title"] for i in issues}


def test_replay_project_skips_closed_issue(replay):
    rec = replay("project")
    issues = ih.load(None, "stefan-jansen/3")
    titles = {i["title"] for i in issues}
    assert rec["closed_title"] not in titles
    assert set(rec["seeds"]) <= titles


def test_json_lists_one_object_per_violation(replay, capsys):
    rec = replay("repo")
    code = ih.main(["--repo", "stefan-jansen/workflow-sandbox", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert code == 1
    expected = sum(len(f) for f in rec["seeds"].values())
    assert len(out["violations"]) == expected
    for v in out["violations"]:
        assert v["repo"] == "stefan-jansen/workflow-sandbox"
        assert isinstance(v["number"], int)
        assert v["field"] in ih.FIELDS
    assert out["checked_at"].endswith("Z")


def test_exit_zero_without_violations(replay, capsys):
    replay("repo")
    code = ih.main(["--repo", "stefan-jansen/workflow-sandbox", "--milestone", "no such milestone"])
    assert code == 0
    assert "0 violations" in capsys.readouterr().out


def test_cli_rejects_bad_project_argument():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--project", "Workflow sandbox"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 2


def test_criteria_may_share_a_section_with_the_tests():
    """Every issue on the present form would be reported as incomplete."""
    issue = json.loads(FIXTURE.read_text())["repo"][0]["data"]["repository"]["issues"]["nodes"][0]
    present = AC.replace("criteria", "criteria and tests")
    empty = EMPTY_AC.replace("criteria", "criteria and tests")
    fields = [
        {v["field"] for v in ih.violations(issue | {"body": body})} for body in (AC, present, empty)
    ]
    assert fields[1] == fields[0]
    assert fields[2] == fields[0] | {"acceptance-criteria"}
