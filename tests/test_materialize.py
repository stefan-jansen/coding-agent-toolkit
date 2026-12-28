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
        assert " assignee " not in hygiene  # the contract stopped requiring one in #45
        for field in ("priority", "milestone-due-date"):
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
        # By description, not by count: a concurrent run may add or delete its own milestones.
        assert not [m for m in sb.milestones_titled("") if str(plan) in (m["description"] or "")]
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


def test_milestone_states_the_criteria_its_issues_cover(monkeypatch, tmp_path):
    """`Covers: 2` in an issue meant nothing on GitHub: the criteria were in a local file."""
    fake = fake_github.FakeGitHub().install(monkeypatch)
    spec = tmp_path / "spec.md"
    spec.write_text(
        "# Spec\n\n## Objective\n\nOrders stop.\n\n## Why\n\n<!-- later -->\n\n"
        "## Acceptance criteria\n\n1. One.\n2. Two.\n\n## In scope\n\n- private notes\n\n"
        "## Out of scope\n\n- Refunds.\n"
    )
    plan = str(PLANS / "sandbox.md")
    args = ["--repo", fake_github.REPO, "--plan", plan, "--spec", str(spec), "--apply"]
    materialize.main(args)
    description = fake.milestone(MILESTONE)["description"]
    assert materialize.TEXT_LINE.sub("", description).rstrip() == (
        "Orders stop.\n\n### Acceptance criteria\n\n1. One.\n2. Two.\n\n"
        f"### Out of scope\n\n- Refunds.\n\nSpec: `{spec}`\nPlan: `{plan}`"
    )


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


# --------------------------------------------------------------------------- keys


def edited(tmp_path: Path, *swaps: tuple[str, str], name: str = "sandbox.md") -> Path:
    """The fixture plan with each (old, new) applied, always at the same path."""
    text = (PLANS / name).read_text()
    for old, new in swaps:
        assert old in text, old
        text = text.replace(old, new)
    plan = tmp_path / "plan.md"
    plan.write_text(text)
    return plan


NO_KEYS = (("Key: probe-one\n", ""), ("Key: probe-two\n", ""))
RETITLE = ("- Probe issue one**", "- Probe issue one, reworded**")


@pytest.mark.github
def test_retitled_plan_issue_keeps_its_issue(tmp_path):
    """Matching by title alone, the second apply created a second issue for the new title."""
    title = f"sandbox {sb.token()} - retitle probe"
    try:
        first = apply(edited(tmp_path), title)
        assert first.returncode == 0, first.stderr
        before = {i["number"]: i["title"] for i in sb.milestone_issues(title)}
        assert sorted(before.values()) == ["Probe issue one", "Probe issue two"]
        second = apply(edited(tmp_path, RETITLE), title)
        assert second.returncode == 0, second.stderr
        after = {i["number"]: i["title"] for i in sb.milestone_issues(title)}
        assert after == {
            n: "Probe issue one, reworded" if t == "Probe issue one" else t
            for n, t in before.items()
        }
        assert "created" not in second.stdout
    finally:
        cleanup(title)


@pytest.mark.github
def test_keyless_issue_adopts_key(tmp_path):
    """Issues 1.9.0 created have no marker: a keyed plan must take them over, not duplicate them,
    and a later title change must then find them by the key."""
    title = f"sandbox {sb.token()} - keyless probe"
    try:
        first = apply(edited(tmp_path, *NO_KEYS), title)
        assert first.returncode == 0, first.stderr
        before = {i["number"]: i for i in sb.milestone_issues(title)}
        assert all(materialize.key_of(i) is None for i in before.values())
        second = apply(edited(tmp_path), title)
        assert second.returncode == 0, second.stderr
        after = {i["number"]: i for i in sb.milestone_issues(title)}
        assert set(after) == set(before)
        assert {i["title"]: materialize.key_of(i) for i in after.values()} == {
            "Probe issue one": "probe-one",
            "Probe issue two": "probe-two",
        }
        for n, issue in after.items():
            assert issue["body"].endswith(before[n]["body"])
        third = apply(edited(tmp_path, RETITLE), title)
        assert third.returncode == 0, third.stderr
        assert {i["number"] for i in sb.milestone_issues(title)} == set(before)
    finally:
        cleanup(title)


def test_duplicate_key_fails_before_writes(monkeypatch, tmp_path):
    """Two plan issues with one key would both be written to the same GitHub issue."""

    def recording_gh(*args, stdin=None):
        if args[:3] == ("api", "--include", "user"):
            return "HTTP/2.0 200 OK\nX-Oauth-Scopes: project, repo\n\n{}"
        if args[:2] == ("api", "--paginate"):
            return ""
        pytest.fail(f"gh write before the duplicate-key error: {args[:4]}")

    monkeypatch.setattr(ih, "gh", recording_gh)
    plan = edited(tmp_path, ("Key: probe-two", "Key: probe-one"))
    with pytest.raises(SystemExit, match="key 'probe-one' is already the key of issue 1"):
        materialize.main(["--repo", fake_github.REPO, "--plan", str(plan), "--apply"])


def titles_and_keys(fake) -> dict[int, tuple[str, str | None]]:
    return {n: (i["title"], materialize.key_of(i)) for n, i in fake.issues.items()}


def test_offline_retitle_and_adoption(monkeypatch, tmp_path, capsys):
    """The two sandbox tests above in one run, for CI, which has no sandbox access."""
    fake = fake_github.FakeGitHub().install(monkeypatch)
    assert apply_offline(fake, edited(tmp_path, *NO_KEYS)) == 0
    assert titles_and_keys(fake) == {1: ("Probe issue one", None), 2: ("Probe issue two", None)}
    assert apply_offline(fake, edited(tmp_path)) == 0
    assert apply_offline(fake, edited(tmp_path, RETITLE)) == 0
    want = {1: ("Probe issue one, reworded", "probe-one"), 2: ("Probe issue two", "probe-two")}
    assert titles_and_keys(fake) == want
    capsys.readouterr()
    assert apply_offline(fake, edited(tmp_path, RETITLE)) == 0
    out = capsys.readouterr().out
    assert "created" not in out and "set " not in out


def test_swapped_titles_follow_the_keys(monkeypatch, tmp_path):
    """Matching the title before the key would leave both issues under the wrong plan entry."""
    fake = fake_github.FakeGitHub().install(monkeypatch)
    apply_offline(fake, edited(tmp_path))
    plan = edited(
        tmp_path,
        ("- Probe issue one**", "- X**"),
        ("- Probe issue two**", "- Probe issue one**"),
        ("- X**", "- Probe issue two**"),
    )
    assert apply_offline(fake, plan) == 0
    assert titles_and_keys(fake) == {
        1: ("Probe issue two", "probe-one"),
        2: ("Probe issue one", "probe-two"),
    }


def test_changed_key_is_refused_before_an_issue_is_written(monkeypatch, tmp_path, capsys):
    """Editing the key of an issue that exists would otherwise create a second issue."""
    fake = fake_github.FakeGitHub().install(monkeypatch)
    apply_offline(fake, edited(tmp_path))
    before = titles_and_keys(fake)
    plan = edited(tmp_path, RETITLE, ("Key: probe-two", "Key: probe-2"))
    assert apply_offline(fake, plan) == 1
    assert "#2 'Probe issue two' carries the key 'probe-two'" in capsys.readouterr().err
    assert titles_and_keys(fake) == before


def test_key_on_two_github_issues_is_refused(monkeypatch, tmp_path, capsys):
    """GitHub's "Duplicate issue" copies the body, marker included."""
    fake = fake_github.FakeGitHub().install(monkeypatch)
    apply_offline(fake, edited(tmp_path))
    fake.add_issue("Copy of probe issue one", fake.issues[1]["body"], 1)
    assert apply_offline(fake, edited(tmp_path)) == 1
    assert "#1 and #3 both carry the key 'probe-one'" in capsys.readouterr().err


def test_key_shared_by_other_plans_issues_does_not_block(monkeypatch, tmp_path):
    """A one-issue plan searches the whole repo, where a duplicated issue of another plan is
    none of its business."""
    fake = fake_github.FakeGitHub().install(monkeypatch)
    for title in ("Other", "Copy of other"):
        body = materialize.with_key(f"{materialize.SINGLE_MARKER}\n", "other")
        fake.add_issue(title, body)
    assert apply_offline(fake, edited(tmp_path, name="single.md")) == 0
    assert titles_and_keys(fake)[3] == ("Single probe issue", "probe-single")


def test_key_is_read_after_a_browser_edit():
    """GitHub's web editor saves CRLF line ends; a key quoted in prose is no marker."""
    marker = materialize.KEY_MARKER.format("probe-one")
    assert materialize.key_of({"body": f"{marker}\r\n{ih.PLAN_MARKER}\r\n"}) == "probe-one"
    assert materialize.key_of({"body": f"Bodies hold `{marker}` lines."}) is None


def test_one_issue_plan_is_retitled_by_key(monkeypatch, tmp_path):
    fake = fake_github.FakeGitHub().install(monkeypatch)
    apply_offline(fake, edited(tmp_path, name="single.md"))
    plan = edited(tmp_path, ("- Single probe issue**", "- Reworded**"), name="single.md")
    assert apply_offline(fake, plan) == 0
    assert titles_and_keys(fake) == {1: ("Reworded", "probe-single")}


def test_one_issue_plan_never_retitles_another_plans_issue(monkeypatch, tmp_path, capsys):
    """One-issue plans share the repo and pick keys independently, so two can collide."""
    fake = fake_github.FakeGitHub().install(monkeypatch)
    apply_offline(fake, PLANS / "single.md")
    plan = edited(tmp_path, ("- Single probe issue**", "- Unrelated work**"), name="single.md")
    assert apply_offline(fake, plan) == 1
    assert "from another plan file" in capsys.readouterr().err
    assert titles_and_keys(fake) == {1: ("Single probe issue", "probe-single")}


@pytest.mark.parametrize("login", [None, "review-owner"])
def test_issue_explains_request_without_default_assignment(monkeypatch, tmp_path, login):
    fake = fake_github.FakeGitHub().install(monkeypatch)
    text = (PLANS / "single.md").read_text()
    text = re.sub(r"^Assignee: .*\n", "", text, flags=re.M)
    if login:
        text = f"Assignee: {login}\n" + text
    plan = tmp_path / "plan.md"
    plan.write_text(text)
    assert not materialize.load_plan(plan, None, None)["warnings"]
    materialize.main(["--repo", fake_github.REPO, "--plan", str(plan), "--apply"])
    (issue,) = fake.issues.values()
    assert issue["assignees"] == ([login] if login else [])
    body = issue["body"]
    assert body.index("### What happens today") < body.index("### Why change it this way?")
    assert body.index("### Why change it this way?") < body.index("### Deliverable")
