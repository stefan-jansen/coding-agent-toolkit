"""update_issues.py brings GitHub in line with a changed plan and overwrites no person's edit."""

from __future__ import annotations

from pathlib import Path

import fake_github
import issue_hygiene as ih
import materialize
import pytest
import sandbox as sb
import update_issues
from test_materialize import cleanup

SANDBOX = (Path(__file__).parent / "fixtures" / "plans" / "sandbox.md").read_text()
MILESTONE = "sandbox - plan-issues probe"
ONE, TWO = 1, 2  # GitHub numbers of the fixture's issues
REASON = "- 2026-12-28: one file is enough (run 3 of probe-one), so probe-two is gone. Approved: S."
FILE = ("`probe-one.txt` in the repo root.", "`probe-1.csv` in the repo root.")
THREE = """
**Issue 3 - Probe issue three**

Key: probe-three
Priority: p2
Blocked by: Issue 1, Issue 2

### Deliverable

`probe-three.txt`, read by Issue 2.
"""


@pytest.fixture
def github(monkeypatch):
    return fake_github.FakeGitHub().install(monkeypatch)


@pytest.fixture
def plan(tmp_path):
    path = tmp_path / "2026-12-28-probe" / "plan.md"
    path.parent.mkdir()
    path.write_text(SANDBOX)
    return path


def change(plan: Path, *swaps: tuple[str, str]) -> None:
    text = plan.read_text()
    for old, new in swaps:
        assert old in text, old
        text = text.replace(old, new, 1)
    plan.write_text(text)


def create(plan: Path) -> None:
    assert materialize.main(["--repo", fake_github.REPO, "--plan", str(plan), "--apply"]) == 0


def update(plan: Path, *flags: str, apply: bool = True) -> int:
    given = ["--repo", fake_github.REPO, "--plan", str(plan), *flags]
    return update_issues.main([*given, "--apply"] if apply else given)


def drop_two(plan: Path, reason: str = "") -> None:
    text = plan.read_text()
    plan.write_text(text[: text.index("**Issue 2")] + (f"## Changes\n\n{reason}\n" * bool(reason)))


def test_a_changed_plan_updates_issue_and_milestone(github, plan):
    create(plan)
    change(plan, FILE, ("- Probe issue one**", "- A csv file**"), ("2027-03-31", "2027-04-07"))
    change(plan, ("Materialises two", "Creates two"))
    assert update(plan) == 0
    one, milestone = github.issues[ONE], github.milestone(MILESTONE)
    assert one["title"] == "A csv file"
    assert "probe-1.csv" in one["body"] and "`probe-one.txt` in the repo root" not in one["body"]
    assert milestone["description"].startswith("Creates two")
    assert milestone["due_on"].startswith("2027-04-07")
    assert github.items()[ONE]["target"] == "2027-04-07"


def test_a_new_issue_is_numbered_linked_and_named_in_the_others(github, plan):
    github.next_number = 40
    create(plan)
    change(plan, FILE[:1] + ("`probe-1.csv`, for Issue 3.",))
    plan.write_text(plan.read_text() + THREE)
    assert update(plan) == 0
    assert github.issues[42]["title"] == "Probe issue three"
    assert "read by Issue #41" in github.issues[42]["body"]
    assert "for Issue #42" in github.issues[40]["body"]
    assert github.blocked_by == {41: {40}, 42: {40, 41}}
    assert github.items()[42] == {"target": "2027-03-31", "status": "Todo"}


def test_links_and_labels_follow_the_plan(github, plan):
    create(plan)
    by_hand = github.add_issue("Filed by hand", "")
    github.blocked_by[TWO].add(by_hand["number"])
    github.issues[ONE]["labels"].append("bug")
    change(plan, ("Priority: p2\nBlocked by: Issue 1\n", "Priority: p1\n"))
    change(plan, ("Key: probe-one\nPriority: p1\n", "Key: probe-one\nPriority: p0\n"))
    change(plan, ("Priority: p0\n", "Priority: p0\nBlocked by: Issue 2\n"))
    assert update(plan) == 0
    assert github.blocked_by == {ONE: {TWO}, TWO: {by_hand["number"]}}
    assert sorted(github.issues[ONE]["labels"]) == ["bug", "priority:p0"]
    assert github.issues[TWO]["labels"] == ["priority:p1"]


def test_a_priority_chosen_on_github_stays(github, plan):
    create(plan)
    github.issues[ONE]["labels"] = ["priority:p2"]
    change(plan, ("Key: probe-one\nPriority: p1", "Key: probe-one\nPriority: p0"))
    assert update(plan) == 0
    assert github.issues[ONE]["labels"] == ["priority:p2"]


EDITS = {
    "reworded": lambda body: body.replace("`probe-one.txt` in", "`probe-one.md` in"),
    "written before the marker": lambda body: materialize.TEXT_LINE.sub("", body),
}


@pytest.mark.parametrize("edit", EDITS.values(), ids=EDITS)
def test_a_text_edited_on_github_stops_the_update(github, plan, capsys, edit):
    create(plan)
    body = github.issues[ONE]["body"] = edit(github.issues[ONE]["body"])
    change(plan, FILE)
    assert update(plan) == 1
    assert f"#{ONE} Probe issue one: its text was edited" in capsys.readouterr().err
    assert github.issues[ONE]["body"] == body
    assert update(plan, "--keep", str(ONE)) == 0
    assert materialize.text_lines(github.issues[ONE]["body"]) == materialize.text_lines(body)
    assert update(plan) == 0  # the answer holds until the plan's text changes again
    assert materialize.text_lines(github.issues[ONE]["body"]) == materialize.text_lines(body)
    change(plan, ("probe-1.csv", "probe-2.csv"))
    assert update(plan) == 1
    assert update(plan, "--overwrite", f"#{ONE}") == 0
    assert "probe-2.csv" in github.issues[ONE]["body"]


def test_an_edit_outside_the_changed_issue_needs_no_decision(github, plan):
    create(plan)
    github.issues[TWO]["body"] = "A note from a person.\r\n" + github.issues[TWO]["body"]
    change(plan, FILE)
    assert update(plan) == 0
    assert "probe-1.csv" in github.issues[ONE]["body"]
    assert github.issues[TWO]["body"].startswith("A note from a person.")


def test_a_save_in_the_browser_is_no_edit(github, plan):
    """GitHub's editor saves every line end as CRLF."""
    create(plan)
    github.issues[ONE]["body"] = github.issues[ONE]["body"].replace("\n", "\r\n")
    change(plan, FILE)
    assert update(plan) == 0
    assert "probe-1.csv" in github.issues[ONE]["body"]


def test_a_milestone_edited_on_github_stops_the_update(github, plan, capsys):
    create(plan)
    github.milestone(MILESTONE)["due_on"] = "2027-05-05T12:00:00Z"
    change(plan, ("Materialises two", "Creates two"))
    assert update(plan) == 1
    assert "milestone sandbox" in capsys.readouterr().err
    assert update(plan, "--keep", "milestone") == 0 and update(plan) == 0
    assert github.milestone(MILESTONE)["due_on"].startswith("2027-05-05")
    assert github.milestone(MILESTONE)["description"].startswith("Materialises two")


def test_a_waiting_note_is_no_edit_and_stays(github, plan):
    """next-issue adds `Blocked: ...` to the issue while it waits for somebody."""
    create(plan)
    github.issues[ONE]["body"] = github.issues[ONE]["body"].replace(
        "\n---\n", "\nBlocked: the data licence, from S.\n\n---\n", 1
    )
    change(plan, FILE)
    assert update(plan) == 0
    body = github.issues[ONE]["body"]
    assert "probe-1.csv" in body and "\nBlocked: the data licence, from S.\n" in body


WAITS = {
    "in a paragraph of its own": "Waits for: the review by the desk, 2027-01-08",
    "marked up, over two lines": "**Waits for:** the desk <!-- asked\non Monday -->",
}


@pytest.mark.parametrize("line", WAITS.values(), ids=WAITS)
def test_a_wait_written_on_github_is_no_edit_and_stays(github, plan, line):
    """Without the line, next-issue would claim the issue before the wait is over."""
    create(plan)
    body = github.issues[ONE]["body"].replace("\n---\n", f"\n{line}\n\n---\n", 1)
    github.issues[ONE]["body"] = body.replace("\n", "\r\n")  # saved in the browser
    for old, new in (FILE, ("probe-1.csv", "probe-2.csv")):
        change(plan, (old, new))
        assert update(plan) == 0
        assert github.issues[ONE]["body"].count(f"\n\n{line}\n\n---\n") == 1
    assert "probe-2.csv" in github.issues[ONE]["body"]


def test_a_wait_of_the_plan_that_is_over_does_not_come_back(github, plan):
    """The line is removed on GitHub when the wait is over; the plan still has it."""
    line = "Waits for: the desk"
    change(plan, ("Key: probe-one\n", f"Key: probe-one\n{line}\n"))
    create(plan)
    assert f"\n{line}\n" in github.issues[ONE]["body"]
    github.issues[ONE]["body"] = github.issues[ONE]["body"].replace(f"{line}\n", "")
    change(plan, FILE)
    assert update(plan) == 0
    assert "probe-1.csv" in github.issues[ONE]["body"] and line not in github.issues[ONE]["body"]


def test_a_quoted_wait_belongs_to_the_text_of_the_plan(github, plan):
    """An example of the line would be taken out of its code block and hold the issue."""
    create(plan)
    example = "\n\n```\nWaits for: the desk\n```"
    change(plan, (FILE[0], FILE[0] + example))
    assert update(plan) == 0
    assert github.issues[ONE]["body"].count("Waits for: the desk") == 1
    assert example in github.issues[ONE]["body"]


def test_a_claimed_issue_stops_the_update(github, plan, capsys):
    create(plan)
    github.branches = [f"issue-{ONE}", "issue-22"]
    change(plan, ("`probe-two.txt` in the repo", "`probe-2.csv` in the repo"))
    assert update(plan) == 0  # the claimed issue does not change
    change(plan, FILE)
    assert update(plan) == 1
    assert f"an agent works on it (branch issue-{ONE})" in capsys.readouterr().err
    assert "probe-1.csv" not in github.issues[ONE]["body"]
    assert update(plan, "--overwrite", str(ONE)) == 0
    assert "probe-1.csv" in github.issues[ONE]["body"]


def test_nothing_is_written_while_one_issue_is_undecided(github, plan):
    create(plan)
    github.branches = [f"issue-{TWO}"]
    change(plan, FILE, ("Materialises two", "Creates two"), ("`probe-two.txt` in", "`p.csv` in"))
    plan.write_text(plan.read_text() + THREE)
    github.writes.clear()
    assert update(plan) == 1
    assert github.writes == []


def test_a_removed_issue_is_closed_as_not_planned(github, plan):
    create(plan)
    drop_two(plan, "- 2026-12-20: an older entry\n" + REASON)
    assert update(plan) == 0
    two = github.issues[TWO]
    assert (two["state"], two["state_reason"]) == ("closed", "not_planned")
    ((number, comment),) = github.comments
    assert number == TWO and REASON.removeprefix("- ") in comment and "older" not in comment
    assert github.issues[ONE]["state"] == "open"


@pytest.mark.parametrize(
    "reason", ["", "- probe-two is gone", "- 2026-12-28: probe-two-b is gone, see run 3"]
)
def test_a_removal_needs_a_recorded_reason(github, plan, capsys, reason):
    create(plan)
    drop_two(plan, reason)
    assert update(plan) == 1
    assert "'## Changes' says why 'probe-two' is gone" in capsys.readouterr().err
    assert github.issues[TWO]["state"] == "open" and github.comments == []


def test_closed_and_foreign_issues_are_left_alone(github, plan, tmp_path):
    create(plan)
    milestone = github.milestone(MILESTONE)["number"]
    github.add_issue("Probe issue three", "Filed by hand, look at this too.", milestone)
    parent = f"{ih.PARENT_MARKER}\n### Objective"
    github.add_issue("sandbox probe", parent, milestone)
    other = tmp_path / "other" / "plan.md"
    other.parent.mkdir()
    other.write_text(SANDBOX.replace("probe-one", "o-one").replace("probe-two", "o-two"))
    loaded = materialize.load_plan(other, None, None)
    github.add_issue("O", materialize.issue_body(loaded, loaded["issues"][0]), milestone)
    github.issues[TWO]["state"] = "closed"
    before = {n: dict(i) for n, i in github.issues.items() if n != ONE}
    change(plan, FILE, ("`probe-two.txt` in the repo", "`probe-2.csv` in the repo"))
    plan.write_text(plan.read_text() + THREE)
    assert update(plan) == 0
    drop_two(plan)
    plan.write_text(plan.read_text() + THREE.replace("Issue 3", "Issue 2").replace(", Issue 2", ""))
    assert update(plan) == 0
    assert "probe-1.csv" in github.issues[ONE]["body"]
    assert {n: github.issues[n] for n in before} == before


def test_a_second_update_changes_nothing(github, plan):
    github.next_number = 40
    create(plan)
    change(plan, FILE, ("2027-03-31", "2027-04-07"))
    plan.write_text(plan.read_text() + THREE + "\n## Changes\n\n- 2026-12-28: probe-three added\n")
    assert update(plan) == 0
    github.writes.clear()
    assert update(plan) == 0
    create(plan)
    assert github.writes == []


def test_a_run_that_stopped_is_completed_by_the_next(github, plan, monkeypatch):
    create(plan)
    change(plan, ("Blocked by: Issue 1\n", ""), FILE)
    real = github.rest

    def stops_at_two(path, method="GET", **fields):
        if method == "PATCH" and path.endswith(f"/issues/{TWO}"):
            raise ih.GhError("502")
        return real(path, method, **fields)

    monkeypatch.setattr(materialize, "rest", stops_at_two)
    assert update(plan) == 1
    monkeypatch.setattr(materialize, "rest", real)
    assert update(plan) == 0
    assert github.blocked_by == {TWO: set()}
    assert "Blocked by:" not in github.issues[TWO]["body"]


def test_the_order_of_the_plan_reaches_the_issues(github, plan):
    """next-issue takes the issues in the order of the numbers in their footers."""
    create(plan)
    text = plan.read_text()
    first, second = text.index("**Issue 1"), text.index("**Issue 2")
    two = text[second:].replace("**Issue 2", "**Issue 1").replace("Blocked by: Issue 1\n", "")
    one = text[first:second].replace("**Issue 1", "**Issue 2")
    plan.write_text(text[:first] + two.rstrip() + "\n\n" + one)
    assert update(plan) == 0
    assert "- Issue 2 in milestone" in github.issues[ONE]["body"]
    assert "- Issue 1 in milestone" in github.issues[TWO]["body"]


def test_the_dry_run_shows_the_change_and_writes_nothing(github, plan, capsys):
    create(plan)
    change(plan, FILE)
    drop_two(plan, REASON)
    plan.write_text(
        plan.read_text().replace(
            "## Changes",
            THREE.replace("3", "2", 1).replace(
                "Blocked by: Issue 1, Issue 2", "Blocked by: Issue 1"
            )
            + "\n## Changes",
        )
    )
    github.writes.clear()
    assert update(plan, apply=False) == 0
    out = capsys.readouterr().out
    assert "-`probe-one.txt` in the repo root." in out
    assert "+`probe-1.csv` in the repo root." in out
    assert "close   #2 Probe issue two" in out
    assert "new     issue 2 - Probe issue three" in out
    assert github.writes == [] and len(github.issues) == 2


def test_a_one_issue_plan_is_updated(github, plan):
    text = SANDBOX[: SANDBOX.index("**Issue 2")]
    plan.write_text(text.replace(f"### Milestone: `{MILESTONE}`\n\n", ""))
    create(plan)
    change(plan, FILE)
    assert update(plan) == 0
    assert "probe-1.csv" in github.issues[ONE]["body"]
    assert materialize.SINGLE_MARKER in github.issues[ONE]["body"]


def test_an_unknown_number_is_refused(github, plan, capsys):
    create(plan)
    change(plan, FILE)
    assert update(plan, "--keep", "77") == 1
    assert "77" in capsys.readouterr().err
    assert update(plan, "--keep", "1", "--overwrite", "1") == 2
    assert "probe-1.csv" not in github.issues[ONE]["body"]


@pytest.mark.github
def test_update_on_the_sandbox(plan, capsys):
    """The stand-in above cannot show that GitHub accepts the calls."""
    title = f"sandbox {sb.token()} - plan update"
    change(plan, (MILESTONE, title))
    given = ["--repo", sb.REPO, "--plan", str(plan), "--apply"]
    try:
        assert materialize.main(given) == 0
        change(plan, FILE, ("Key: probe-one\nPriority: p1", "Key: probe-one\nPriority: p2"))
        drop_two(plan)
        three = THREE.replace("Issue 3", "Issue 2").replace(", Issue 2", "")
        plan.write_text(plan.read_text() + three + "\n## Changes\n\n" + REASON + "\n")
        assert update_issues.main(given[:-1]) == 0
        print(capsys.readouterr().out)
        assert update_issues.main(given) == 0
        issues = {i["title"]: i for i in sb.milestone_issues(title)}
        one, two, three = (issues[f"Probe issue {n}"] for n in ("one", "two", "three"))
        assert "probe-1.csv" in one["body"]
        assert [lb["name"].lower() for lb in one["labels"]] == ["priority:p2"]
        assert (two["state"], two["state_reason"]) == ("closed", "not_planned")
        assert sb.blocked_by(three["number"]) == [one["number"]]
        change(plan, ("Blocked by: Issue 1\n", ""))
        assert update_issues.main(given) == 0
        assert sb.blocked_by(three["number"]) == []
        capsys.readouterr()
        assert update_issues.main(given) == 0
        assert "change" not in capsys.readouterr().out
    finally:
        cleanup(title)
