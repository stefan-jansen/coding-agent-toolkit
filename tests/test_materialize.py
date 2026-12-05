"""plan-issues (materialize.py) builds the issue contract on GitHub, and a re-run creates nothing.

Integration tests against the sandbox repo and Project. Counts come from the
GitHub API, read independently of the script.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import issue_hygiene as ih
import materialize
import pytest
import sandbox as sb

SCRIPT = Path(materialize.__file__)
PLANS = Path(__file__).parent / "fixtures" / "plans"


def apply(plan: Path, milestone: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--repo",
            sb.REPO,
            "--plan",
            str(plan),
            "--milestone",
            milestone,
            "--apply",
        ],
        capture_output=True,
        text=True,
    )


def counts(milestone: str, project: int | None) -> dict:
    issues = sb.milestone_issues(milestone)
    numbers = {i["number"] for i in issues}
    items = sb.project_items(project) if project else {}
    return {
        "issues": len(issues),
        "links": sb.sub_issue_links(issues),
        "labels": sorted(sb.priority_labels()),
        "projects": sb.projects_titled(),
        "items": len(numbers & set(items)),
    }


def cleanup(milestone: str) -> None:
    numbers = {i["number"] for i in sb.milestone_issues(milestone)}
    for n in numbers | set(sb.issues_mentioning(f"milestone `{milestone}`")):
        sb.delete_issue(n)
    number = sb.milestone_number(milestone)
    if number:
        sb.delete_milestone(number)


@pytest.fixture(scope="module")
def two_runs():
    title = f"sandbox {sb.token()} - plan-issues probe"
    # A label that differs from the plan's only in case must be reused, not recreated.
    sb.ensure_label("priority:p1")
    labels = {lb.lower(): lb for lb in sb.priority_labels()}
    if "priority:p2" not in labels:
        sb.ensure_label("Priority:P2")
    elif labels["priority:p2"] == "priority:p2":
        ih.rest(f"repos/{sb.REPO}/labels/priority:p2", "PATCH", new_name="Priority:P2")
    project = sb.project_number()
    try:
        before = counts(title, project)
        first = apply(PLANS / "sandbox.md", title)
        project = project or sb.project_number()
        after_first = counts(title, project)
        second = apply(PLANS / "sandbox.md", title)
        after_second = counts(title, project)
        yield {
            "title": title,
            "project": project,
            "before": before,
            "first": first,
            "after_first": after_first,
            "second": second,
            "after_second": after_second,
        }
    finally:
        cleanup(title)
        # Other suites file issues with `gh issue create --label priority:p2`, which
        # matches label names case-sensitively.
        ih.rest(f"repos/{sb.REPO}/labels/Priority:P2", "PATCH", new_name="priority:p2")


@pytest.mark.github
def test_first_apply_builds_the_contract(two_runs):
    r = two_runs
    assert r["first"].returncode == 0, r["first"].stderr
    got = r["after_first"]
    assert got["issues"] == 3  # one parent, one sub-issue per plan issue
    assert got["links"] == 2
    assert got["projects"] == 1
    assert got["items"] == 3
    assert got["labels"] == r["before"]["labels"]  # Priority:P2 reused despite the case
    issues = sb.milestone_issues(r["title"])
    milestone = sb.milestones_titled(r["title"])[0]
    assert milestone["due_on"].startswith("2027-03-31")
    subs = [i for i in issues if ih.PLAN_MARKER in i["body"]]
    assert {i["title"] for i in subs} == {"Probe issue one", "Probe issue two"}
    for i in issues:
        assert [a["login"] for a in i["assignees"]] == [sb.ASSIGNEE]
        assert len([lb for lb in i["labels"] if lb["name"].lower().startswith("priority:")]) == 1
    for i in subs:
        for name in ("Deliverable", "Acceptance criteria", "Tests"):
            assert ih.has_content(ih.section(i["body"], name)), (i["title"], name)
    items = sb.project_items(r["project"])
    for i in issues:
        assert items[i["number"]] == {"target": "2027-03-31", "status": "Todo"}


@pytest.mark.github
def test_hygiene_reports_no_violation_on_the_result(two_runs):
    assert "0 violations" in two_runs["first"].stdout
    proc = subprocess.run(
        [sys.executable, ih.__file__, "--repo", sb.REPO, "--milestone", two_runs["title"]],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout


@pytest.mark.github
def test_second_apply_creates_nothing(two_runs):
    r = two_runs
    assert r["second"].returncode == 0, r["second"].stderr
    assert r["after_second"] == r["after_first"]
    assert "created" not in r["second"].stdout


@pytest.mark.github
def test_old_shape_plan_materialises_and_reports_missing_fields():
    title = f"sandbox {sb.token()} - old-shape probe"
    try:
        proc = apply(PLANS / "old-shape.md", title)
        assert proc.returncode == 0, proc.stderr
        issues = sb.milestone_issues(title)
        assert len(issues) == 3
        hygiene = proc.stdout[proc.stdout.index("issue_hygiene:") :]
        for field in ("assignee", "priority", "milestone-due-date"):
            rows = [ln for ln in hygiene.splitlines() if re.search(rf"#\d+\s+{field}\s", ln)]
            assert len(rows) == 3, (field, hygiene)
        assert "violations" in hygiene and "0 violations" not in hygiene
    finally:
        cleanup(title)


def test_dry_run_touches_nothing(monkeypatch, capsys):
    def no_gh(*args, **kwargs):
        raise AssertionError("dry run called gh")

    monkeypatch.setattr(ih, "gh", no_gh)
    code = materialize.main(["--repo", sb.REPO, "--plan", str(PLANS / "sandbox.md")])
    out = capsys.readouterr().out
    assert code == 0
    assert "due 2027-03-31" in out and "Workflow sandbox" in out
    assert "sub-issue 2 - Probe issue two  (priority:p2" in out


def scope_probe(scopes: str | None):
    """A fake gh: answers the token-scope probe, records every other call and stops there."""
    calls = []

    def fake_gh(*args, stdin=None):
        calls.append(args)
        if args[:3] == ("api", "--include", "user"):
            header = f"X-Oauth-Scopes: {scopes}\n" if scopes is not None else ""
            return f"HTTP/2.0 200 OK\nContent-Type: application/json\n{header}\n{{}}"
        raise ih.GhError("stop after the first call past the probe")

    return calls, fake_gh


def apply_sandbox_plan() -> int:
    return materialize.main(["--repo", sb.REPO, "--plan", str(PLANS / "sandbox.md"), "--apply"])


@pytest.mark.parametrize("scopes", ["gist, read:org, repo", ""])
def test_apply_without_project_scope_creates_nothing(monkeypatch, capsys, scopes):
    """A token without `project` used to create labels, milestone and issues, then fail."""
    calls, fake_gh = scope_probe(scopes)
    monkeypatch.setattr(ih, "gh", fake_gh)
    assert apply_sandbox_plan() == 1
    assert calls == [("api", "--include", "user")]
    assert "gh auth refresh -h github.com -s project" in capsys.readouterr().err


@pytest.mark.parametrize("scopes", ["gist, project, read:org, repo", None])
def test_apply_proceeds_with_project_scope_or_unreported_scopes(monkeypatch, scopes):
    """None: a fine-grained token reports no scopes, and the run must not refuse it."""
    calls, fake_gh = scope_probe(scopes)
    monkeypatch.setattr(ih, "gh", fake_gh)
    apply_sandbox_plan()
    assert calls[1][:3] == ("api", "--paginate", f"repos/{sb.REPO}/labels?per_page=100")
