"""plan-issues (materialize.py) builds the issue contract on GitHub, and a re-run creates nothing.

Integration tests against the sandbox repo and Project. Counts come from the
GitHub API, read independently of the script.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path

import fake_github
import issue_hygiene as ih
import materialize
import pytest
import sandbox as sb

SCRIPT = Path(materialize.__file__)
PLANS = Path(__file__).parent / "fixtures" / "plans"


def apply(plan: Path, milestone: str | None) -> subprocess.CompletedProcess:
    override = ["--milestone", milestone] if milestone else []
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--repo", sb.REPO, "--plan", str(plan), *override, "--apply"],
        capture_output=True,
        text=True,
    )


def counts(milestone: str, project: int | None) -> dict:
    issues = sb.milestone_issues(milestone)
    numbers = {i["number"] for i in issues}
    items = sb.project_items(project) if project else {}
    # The Project listing can trail addProjectV2ItemById by seconds: in one run it showed
    # 2 of 3 items right after an apply that added all 3. An item that is really missing
    # still fails, after the wait.
    for _ in range(15):
        if not project or not numbers or numbers <= set(items):
            break
        time.sleep(2)
        items = sb.project_items(project)
    return {
        "issues": len(issues),
        "links": sb.sub_issue_links(issues),
        "labels": sorted(sb.priority_labels()),
        "projects": sb.projects_titled(),
        "items": len(numbers & set(items)),
        "blocked_by": sum(len(sb.blocked_by(n)) for n in numbers),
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
    assert got["issues"] == 2  # one per plan issue, no parent
    assert got["links"] == 0
    assert got["projects"] == 1
    assert got["items"] == 2
    assert got["labels"] == r["before"]["labels"]  # Priority:P2 reused despite the case
    issues = sb.milestone_issues(r["title"])
    milestone = sb.milestones_titled(r["title"])[0]
    assert milestone["due_on"].startswith("2027-03-31")
    assert milestone["description"].startswith("Materialises two issues in the sandbox repo")
    assert f"Plan: `{PLANS / 'sandbox.md'}`" in milestone["description"]
    subs = [i for i in issues if ih.PLAN_MARKER in i["body"]]
    assert (
        {i["title"] for i in subs}
        == {"Probe issue one", "Probe issue two"}
        == {i["title"] for i in issues}
    )
    for i in issues:
        assert [a["login"] for a in i["assignees"]] == [sb.ASSIGNEE]
        assert len([lb for lb in i["labels"] if lb["name"].lower().startswith("priority:")]) == 1
    for i in subs:
        for name in ("Deliverable", "Acceptance criteria", "Tests"):
            assert ih.has_content(ih.section(i["body"], name)), (i["title"], name)
    items = sb.project_items(r["project"])
    for i in issues:
        assert items[i["number"]] == {"target": "2027-03-31", "status": "Todo"}


def subs_by_title(title: str) -> dict[str, dict]:
    return {i["title"]: i for i in sb.milestone_issues(title) if ih.PLAN_MARKER in i["body"]}


@pytest.mark.github
def test_cross_references_use_github_numbers(two_runs):
    """Plan bodies used to keep "Issue 1", which on GitHub links whatever #1 is."""
    subs = subs_by_title(two_runs["title"])
    one, two = subs["Probe issue one"]["number"], subs["Probe issue two"]["number"]
    body = subs["Probe issue two"]["body"]
    assert f"Gated on issue #{one}: needs Issue #{one}'s file" in body
    assert f"Blocked by: Issue #{one}" in body
    assert '"Issue 1" and `Issue 1`' in body  # quoted and code text stay as written
    assert "- Issue 2 in milestone" in body  # the footer keeps plan numbering
    assert two != 2 or one != 1


@pytest.mark.github
def test_blocked_by_links_idempotent(two_runs):
    subs = subs_by_title(two_runs["title"])
    one, two = subs["Probe issue one"]["number"], subs["Probe issue two"]["number"]
    assert sb.blocked_by(two) == [one]
    assert sb.blocked_by(one) == []
    assert two_runs["after_first"]["blocked_by"] == two_runs["after_second"]["blocked_by"] == 1
    assert "found   reference rewrite" in two_runs["second"].stdout
    assert "found   blocked-by link" in two_runs["second"].stdout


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
        assert len(issues) == 2
        hygiene = proc.stdout[proc.stdout.index("issue_hygiene:") :]
        for field in ("assignee", "priority", "milestone-due-date"):
            rows = [ln for ln in hygiene.splitlines() if re.search(rf"#\d+\s+{field}\s", ln)]
            assert len(rows) == 2, (field, hygiene)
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
    assert "    issue 2 - Probe issue two  (priority:p2" in out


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


NUMBERS = {1: 20, 2: 21, 3: 22, 4: 23, 5: 24}


@pytest.mark.parametrize(
    "text, want",
    [
        ("Needs Issue 1.", "Needs Issue #20."),
        ("Gated on issues 1 and 3.", "Gated on issues #20 and #22."),
        ("Issues 2-4 land first.", "Issues #21, #22 and #23 land first."),
        ("Issues 1, 2 and 5", "Issues #20, #21 and #24"),
        ("Blocked by: Issue 1, Issue 2", "Blocked by: Issue #20, Issue #21"),
        ("Issue 9 is another plan's.", "Issue 9 is another plan's."),
        ('quoted "Needs Issue 1" and `Issue 1`', 'quoted "Needs Issue 1" and `Issue 1`'),
        ("Issue #7 upstream", "Issue #7 upstream"),
    ],
)
def test_rewrite_refs(text, want):
    assert materialize.rewrite_refs(text, NUMBERS) == want


def test_rewrite_refs_leaves_the_footer_and_is_idempotent():
    body = "Needs Issue 1.\n\n---\n\n**Plan reference**: `p.md` - Issue 2 in milestone `m`."
    once = materialize.rewrite_refs(body, NUMBERS)
    assert once == body.replace("Needs Issue 1.", "Needs Issue #20.")
    assert materialize.rewrite_refs(once, NUMBERS) == once


def project_target(number: int, wait: float = 30) -> str | None:
    """The item's Target date; Project field values read back seconds after the write."""
    deadline = time.monotonic() + wait
    while True:
        target = sb.project_items(sb.project_number()).get(number, {}).get("target")
        if target or time.monotonic() > deadline:
            return target
        time.sleep(3)


@pytest.mark.github
def test_single_issue_plan_creates_issue_only(tmp_path):
    """One issue, no milestone, no parent; a re-run creates nothing."""
    title = f"Single probe issue {sb.token()}"
    plan = tmp_path / "plan.md"
    plan.write_text((PLANS / "single.md").read_text().replace("Single probe issue", title))
    milestones_before = len(sb.milestones_titled(""))
    numbers: list[int] = []
    try:
        first = apply(plan, None)
        assert first.returncode == 0, first.stderr
        numbers = sb.issues_mentioning(str(plan))
        assert len(numbers) == 1
        issue = sb.issue(numbers[0])
        assert issue["milestone"] is None
        assert sb.sub_issue_links([issue]) == 0 and not issue.get("parent_issue_url")
        assert [a["login"] for a in issue["assignees"]] == [sb.ASSIGNEE]
        assert project_target(numbers[0]) == "2027-03-31", first.stdout
        assert len(sb.milestones_titled("")) == milestones_before
        assert "0 violations" in first.stdout
        second = apply(plan, None)
        assert second.returncode == 0, second.stderr
        assert "created" not in second.stdout
        assert sb.issues_mentioning(str(plan)) == numbers
    finally:
        for n in numbers:
            sb.delete_issue(n)


def test_dry_run_of_single_issue_plan_names_no_milestone(capsys):
    assert materialize.main(["--repo", sb.REPO, "--plan", str(PLANS / "single.md")]) == 0
    out = capsys.readouterr().out
    assert "milestone: none (one-issue plan" in out and "parent:" not in out


# --------------------------------------------------------------------------- offline apply


def apply_offline(fake, plan: Path = PLANS / "sandbox.md") -> int:
    return materialize.main(["--repo", fake_github.REPO, "--plan", str(plan), "--apply"])


MILESTONE = "sandbox - plan-issues probe"


def test_apply_builds_milestone_issues_and_project_without_a_parent(monkeypatch, capsys):
    """Before 1.11.0 a multi-issue plan also got a parent issue and sub-issue links."""
    fake = fake_github.FakeGitHub().install(monkeypatch)
    assert apply_offline(fake) == 0
    out = capsys.readouterr().out
    ms = fake.milestone(MILESTONE)
    issues = fake.in_milestone(ms["number"])
    assert sorted(i["title"] for i in issues) == ["Probe issue one", "Probe issue two"]
    assert all(ih.PARENT_MARKER not in i["body"] for i in issues)
    assert fake.sub_issue_links == []
    assert "parent" not in out and "sub-issue" not in out
    assert ms["due_on"] == "2027-03-31T12:00:00Z"
    assert ms["description"].startswith("Materialises two issues in the sandbox repo")
    assert f"Plan: `{PLANS / 'sandbox.md'}`" in ms["description"]
    one, two = (
        next(i["number"] for i in issues if i["title"] == t)
        for t in ("Probe issue one", "Probe issue two")
    )
    assert fake.blocked_by == {two: {one}}
    assert fake.items() == {
        one: {"target": "2027-03-31", "status": "Todo"},
        two: {"target": "2027-03-31", "status": "Todo"},
    }


def test_offline_second_apply_creates_nothing(monkeypatch, capsys):
    fake = fake_github.FakeGitHub().install(monkeypatch)
    apply_offline(fake)
    before = (len(fake.issues), dict(fake.blocked_by), fake.items(), list(fake.labels))
    capsys.readouterr()
    assert apply_offline(fake) == 0
    out = capsys.readouterr().out
    assert "created" not in out
    assert (len(fake.issues), dict(fake.blocked_by), fake.items(), list(fake.labels)) == before


def test_apply_on_a_milestone_with_a_legacy_parent_leaves_the_parent(monkeypatch, capsys):
    """A milestone an earlier version made keeps its parent: no link to it, no item for it,
    and it is never taken for a plan issue. The milestone's empty description is filled."""
    fake = fake_github.FakeGitHub().install(monkeypatch)
    number = fake.add_milestone(MILESTONE, "2027-03-31")
    parent = fake.add_issue("sandbox probe", f"{ih.PARENT_MARKER}\n### Objective", number)
    assert apply_offline(fake) == 0
    issues = [i for i in fake.in_milestone(number) if i["number"] != parent["number"]]
    assert len(issues) == 2
    assert fake.sub_issue_links == []
    assert parent["number"] not in fake.items()
    assert fake.issues[parent["number"]]["body"] == f"{ih.PARENT_MARKER}\n### Objective"
    assert fake.milestone(MILESTONE)["description"].startswith("Materialises two issues")


def test_dry_run_names_no_parent(capsys):
    assert materialize.main(["--repo", sb.REPO, "--plan", str(PLANS / "sandbox.md")]) == 0
    out = capsys.readouterr().out
    assert "parent" not in out and "sub-issue" not in out
    assert "    issue 1 - Probe issue one  (priority:p1" in out
    assert "milestone description: objective" in out
