"""ship refuses a PR without its evidence or the tests its issue names, and merges a complete one.

PR bodies are rendered from the template in next-issue/SKILL.md, so a template
that dropped a section would fail here too. The GitHub tests open real PRs in
the sandbox repo with the commands the skills give.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import check_pr
import close_milestone as cm
import issue_hygiene as ih
import pytest
import sandbox as sb
from pr_probe import ISSUE_BODY, NAMED_ID, gh, name_tests, open_pr, render

SCRIPT = Path(check_pr.__file__)
CHECKS = json.loads((Path(__file__).parent / "fixtures" / "checks_recorded.json").read_text())


def drop_section(body: str, name: str) -> str:
    return re.sub(rf"^## {name}\n.*?(?=^## |\Z)", "", body, flags=re.S | re.M)


# --- offline: the gate on PR bodies people write --------------------------------

ISSUES = [{"number": 7, "title": "Probe", "body": ISSUE_BODY}]


def pr(body: str, commits=()) -> dict:
    return {"body": body, "commits": list(commits)}


def test_rendered_template_passes_and_each_dropped_section_is_named():
    body = name_tests(render(7))
    assert check_pr.gate(pr(body), ISSUES) == []
    unnamed = f"PR Tests section does not name `{NAMED_ID}` from issue #7"
    for name in check_pr.SECTIONS:
        assert check_pr.gate(pr(drop_section(body, name)), ISSUES) == [
            f"PR body has no non-empty '{name}' section",
            *([unnamed] if name == "Tests" else []),
        ]


@pytest.mark.parametrize(
    "layout",
    [
        "#### {name}\n\nsearched skills/ test_probe_named\n",
        "**{name}**\nsearched skills/ test_probe_named\n",
        "<details>\n<summary>{name}</summary>\n\nsearched skills/ test_probe_named\n</details>\n",
    ],
    ids=["h4", "bold", "details"],
)
def test_sections_count_at_any_heading_level_and_in_details(layout):
    body = "Closes #7\n\n" + "".join(layout.format(name=n) for n in check_pr.SECTIONS)
    assert check_pr.gate(pr(body), ISSUES) == []


def test_empty_section_is_missing():
    body = name_tests(render(7)).replace(
        "## Performance\n\nFilled in for the probe PR.", "## Performance\n\n<!-- todo -->"
    )
    assert check_pr.gate(pr(body), ISSUES) == ["PR body has no non-empty 'Performance' section"]


def test_named_evidence_is_the_leading_backticked_item_of_each_tests_bullet():
    issue_body = (
        "### Deliverable\n\n- `skills/x.py`: not evidence\n\n### Tests\n\n"
        "- `tests/test_a.py::test_one`: fails on A, with `inline` code ignored.\n"
        "* `uv run pytest -q -m github`: the sandbox run.\n"
        "Prose naming `not_a_bullet`.\n"
    )
    assert check_pr.named_evidence(issue_body) == [
        "tests/test_a.py::test_one",
        "uv run pytest -q -m github",
    ]
    assert check_pr.mentioned("tests/test_a.py::test_one", "test_one failed on A")
    assert not check_pr.mentioned("uv run pytest -q -m github", "ran pytest")


def test_named_evidence_below_criteria():
    """Fails when a check listed under its criterion is not asked for in the PR."""
    issue_body = (
        "### Acceptance criteria and tests\n\n- A closed window stops `new` orders.\n"
        "  - `tests/test_a.py::test_closed`: fails when one is sent.\n\n"
        "### Review evidence\n\n- `skills/x.py`: not a check\n"
    )
    assert check_pr.named_evidence(issue_body) == ["tests/test_a.py::test_closed"]


def test_closing_references_come_from_commits_and_body():
    text = "Fixes: #3, resolved Stefan-Jansen/workflow-sandbox#4, closes other/repo#5, #6"
    assert check_pr.keyword_refs(text, sb.REPO) == {(sb.REPO, 3), (sb.REPO, 4), ("other/repo", 5)}
    got = check_pr.closing_refs(pr("Closes #2.", commits=["feat: x\n\nCloses #7."]), sb.REPO)
    assert got == {(sb.REPO, 2), (sb.REPO, 7)}


def fake_pr_closing(monkeypatch, body: str, issues: dict[str, dict]) -> None:
    """GitHub with PR 1 of o/code and the given issues by path; anything else is a 404."""
    raw = {"title": "t", "body": body, "milestone": None, "head": {"sha": "s"}}
    known = {"repos/o/code/pulls/1": raw | {"base": {"ref": "main"}}}
    known |= {f"repos/{path}": issue for path, issue in issues.items()}

    def rest(path, method="GET", **fields):
        if path not in known:
            raise cm.ih.GhError(f"404 {path}")
        return known[path]

    monkeypatch.setattr(check_pr.ih, "rest", rest)
    monkeypatch.setattr(check_pr.ih, "rest_list", lambda path: [])
    monkeypatch.setattr(check_pr, "fetch_checks", lambda repo, sha: None)


def test_gate_reads_an_issue_in_another_repository(monkeypatch, capsys):
    """Fails when a library's planned issue, kept in its own repository, is not gated,
    or when issue 7 of one repository is taken for issue 7 of the other."""
    body = (
        "Closes o/Plans#7. Closes #7.\n\n## Reuse\nx\n## Performance\nx\n"
        "## Tests\n- `test_code`: fails on x\n"
    )
    issues = {
        "o/plans/issues/7": {"number": 7, "body": "### Tests\n\n- `test_planned`: fails on y\n"},
        "o/code/issues/7": {"number": 7, "body": "### Tests\n\n- `test_code`: fails on x\n"},
    }
    fake_pr_closing(monkeypatch, body, issues)
    assert check_pr.main(["--repo", "o/code", "--pr", "1", "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["closes"] == ["#7", "o/plans#7"]
    assert out["problems"] == ["PR Tests section does not name `test_planned` from issue o/plans#7"]


def test_an_unreadable_issue_in_another_repository_refuses(monkeypatch, capsys):
    """Fails when an issue the token cannot read counts as no issue at all."""
    body = "Closes o/plans#7.\n\n## Reuse\nx\n## Performance\nx\n## Tests\nx\n"
    fake_pr_closing(monkeypatch, body, {})
    assert check_pr.main(["--repo", "o/code", "--pr", "1"]) == 2
    assert "o/plans/issues/7" in capsys.readouterr().err


@pytest.mark.parametrize("doc", ["skills/ship/SKILL.md", "codex/prompts/ship.md"])
def test_ship_footer_pattern_keeps_references_to_other_repositories(doc):
    """Fails when the squash commit loses the reference, or takes a line of prose for one."""
    text = (Path(__file__).parent.parent / doc).read_text()
    pattern = re.search(r"\| grep -Ei '([^']+)'", text).group(1)
    lines = ["Closes #3.", "fixes o-1/plans.dev#20.", "Closes the gap (#4)", "See o/plans#5"]
    got = subprocess.run(
        ["grep", "-Ei", pattern], input="\n".join(lines), capture_output=True, text=True
    )
    assert got.stdout.splitlines() == lines[:2]


@pytest.mark.parametrize(
    "case, expected",
    [
        ("running", ["check 'pytest (3.x)' is in_progress", "check 'pytest (3.9)' is queued"]),
        (
            "failed",
            ["check 'pytest (3.9)' concluded failure", "check 'pytest (3.x)' concluded failure"],
        ),
        (
            "statuses",
            [
                "status 'ci/lint' is failure",
                "status 'ci/deploy' is pending",
                "status 'ci/build' is error",
            ],
        ),
        ("green", []),
        ("none", []),
    ],
    ids=["running", "failed", "statuses", "green", "none"],
)
def test_gate_refuses_pending_or_failed_checks(case, expected):
    """Fails on a gate that ignores the head commit's checks, as check_pr did before 1.10.0
    (only merge_guard read them), or that counts a queued or running check as green."""
    body = name_tests(render(7))
    checks = CHECKS.get(case, {"check_runs": [], "statuses": []})
    assert check_pr.gate({**pr(body), "checks": checks}, ISSUES) == expected


def test_gate_follows_the_branchs_required_checks_when_it_has_them():
    """Fails on a gate that refuses a PR over a check the base branch does not require.

    A matrix job GitHub never schedules onto a runner lands as `cancelled` with no
    runner and no steps, so gating every check blocks a merge the branch itself
    would accept. The required ones are still gated, including one that is missing
    from the head's checks altogether.
    """
    body = name_tests(render(7))
    checks = {
        "check_runs": [
            {"name": "pytest (3.9)", "status": "completed", "conclusion": "success"},
            {"name": "pytest (3.x)", "status": "completed", "conclusion": "cancelled"},
        ],
        "statuses": [{"context": "ci/lint", "state": "failure"}],
    }
    gated = {**pr(body), "checks": checks}

    assert check_pr.gate({**gated, "required": {"pytest (3.9)"}}, ISSUES) == []
    assert check_pr.gate({**gated, "required": {"pytest (3.x)"}}, ISSUES) == [
        "check 'pytest (3.x)' concluded cancelled"
    ]
    assert check_pr.gate({**gated, "required": {"ci/lint"}}, ISSUES) == [
        "status 'ci/lint' is failure"
    ]
    assert check_pr.gate(
        {**gated, "required": {"pytest (3.9)", "build (macos, 3.12)"}}, ISSUES
    ) == ["required check 'build (macos, 3.12)' has not reported"]
    # No readable list: every check is gated, as before.
    assert check_pr.gate(gated, ISSUES) == [
        "check 'pytest (3.x)' concluded cancelled",
        "status 'ci/lint' is failure",
    ]


def test_required_contexts_are_none_when_absent_or_unreadable(monkeypatch):
    """Fails on a fetch that lets an unprotected or admin-only branch gate nothing."""
    calls = []

    def rest(path, method="GET", **fields):
        calls.append(path)
        if "no-checks" in path:
            return {"required_status_checks": None}
        if "forbidden" in path:
            raise cm.ih.GhError("404")
        return {"required_status_checks": {"contexts": ["build (macos-latest, 3.12)"]}}

    monkeypatch.setattr(check_pr.ih, "rest", rest)
    assert check_pr.fetch_required_contexts(sb.REPO, "forbidden") is None
    assert check_pr.fetch_required_contexts(sb.REPO, "no-checks") is None
    assert check_pr.fetch_required_contexts(sb.REPO, "main") == {"build (macos-latest, 3.12)"}
    assert calls and all(p.endswith("/protection") for p in calls)


def test_milestone_closes_only_when_nothing_but_parents_is_open():
    parent = {"number": 1, "body": f"{cm.ih.PARENT_MARKER}\n### Objective"}
    sub = {"number": 2, "body": "<!-- plan-issues -->"}
    assert cm.parents_to_close([parent, sub]) is None
    assert cm.parents_to_close([parent]) == [1]
    assert cm.parents_to_close([]) == []


def fake_milestone(monkeypatch, listed: list[dict], closed: set[int]) -> list[tuple]:
    """GitHub for close_milestone: milestone 5 is open, the open-issue listing returns
    `listed` (it lags, so an issue in `closed` is listed but reads closed on its own).
    Returns the writes close_milestone makes."""
    writes: list[tuple] = []

    def rest(path, method="GET", **fields):
        if method != "GET":
            writes.append((path, fields))
            return {}
        if path.endswith("/milestones/5"):
            return {"title": "m", "state": "open"}
        number = int(path.rsplit("/", 1)[1])
        return {"state": "closed" if number in closed else "open"}

    monkeypatch.setattr(cm.ih, "rest", rest)
    monkeypatch.setattr(cm.ih, "rest_list", lambda path: listed)
    return writes


PLAN_ISSUE = {"number": 2, "body": f"{ih.PLAN_MARKER}\n### Acceptance criteria\n\n- done"}
LEGACY_PARENT = {"number": 1, "body": f"{ih.PARENT_MARKER}\n### Objective"}
CLOSE_MILESTONE = ("repos/o/r/milestones/5", {"state": "closed"})


def test_milestone_without_parent_closes_after_its_last_issue(monkeypatch, capsys):
    """A milestone plan-issues made without a parent closes once its last issue does;
    fails if closing waits for a parent issue to close."""
    writes = fake_milestone(monkeypatch, [PLAN_ISSUE], closed={2})
    assert cm.main(["--repo", "o/r", "--milestone", "5"]) == 0
    assert writes == [CLOSE_MILESTONE]
    assert capsys.readouterr().out.strip() == "closed milestone 'm'"


def test_milestone_without_parent_stays_open_while_an_issue_is_open(monkeypatch, capsys):
    writes = fake_milestone(monkeypatch, [PLAN_ISSUE], closed=set())
    assert cm.main(["--repo", "o/r", "--milestone", "5"]) == 0
    assert writes == []
    assert capsys.readouterr().out.strip() == "milestone 'm' stays open: #2"


def test_legacy_parent_closes_with_its_milestone(monkeypatch, capsys):
    """A milestone made before 1.11.0 has a parent; it closes, completed, before the
    milestone does. Fails if the parent is left open."""
    writes = fake_milestone(monkeypatch, [LEGACY_PARENT, PLAN_ISSUE], closed={2})
    assert cm.main(["--repo", "o/r", "--milestone", "5"]) == 0
    assert writes == [
        ("repos/o/r/issues/1", {"state": "closed", "state_reason": "completed"}),
        CLOSE_MILESTONE,
    ]
    assert capsys.readouterr().out.strip() == "closed milestone 'm', parent #1"


# --- GitHub: real PRs in the sandbox ---------------------------------------------


def ship_check(number: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--repo", sb.REPO, "--pr", str(number)],
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="module")
def prs():
    run = sb.token()
    m1, m2 = f"sandbox {run} - ship probe", f"sandbox {run} - ship one of two"
    made = {"issues": [], "milestones": [], "prs": [], "run": run}
    try:
        made["milestones"] += [sb.create_milestone(m1, None), sb.create_milestone(m2, None)]
        parent = sb.gh_issue_create(
            f"{run} parent", f"{ih.PARENT_MARKER}\n### Objective\n\nprobe", milestone=m1
        )
        i1 = sb.gh_issue_create(f"{run} shipped issue", ISSUE_BODY, milestone=m1)
        i2 = sb.gh_issue_create(f"{run} issue in its own PR", ISSUE_BODY, milestone=m2)
        i3 = sb.gh_issue_create(f"{run} issue still open", ISSUE_BODY, milestone=m2)
        made["issues"] += [parent, i1, i2, i3]
        complete = name_tests(render(i1))
        bodies = {name: drop_section(complete, name) for name in check_pr.SECTIONS}
        bodies["complete"] = complete
        bodies["unnamed"] = render(i1)
        for k, (case, body) in enumerate(bodies.items()):
            made["prs"].append((case, open_pr(run, k, m1, body, [i1])))
        made["prs"].append(("one of two", open_pr(run, 9, m2, name_tests(render(i2)), [i2])))
        red = open_pr(run, 10, m1, complete, [i1])
        head = ih.rest(f"repos/{sb.REPO}/pulls/{red}")["head"]["sha"]
        ih.rest(f"repos/{sb.REPO}/statuses/{head}", "POST", state="failure", context="probe/red")
        made["prs"].append(("red check", red))
        made.update(m1=m1, m1_number=made["milestones"][0], i1=i1, parent=parent)
        made["checks"] = {case: ship_check(n) for case, n in made["prs"]}
        yield made
    finally:
        for _, n in made["prs"]:
            if ih.rest(f"repos/{sb.REPO}/pulls/{n}")["state"] == "open":
                ih.rest(f"repos/{sb.REPO}/pulls/{n}", "PATCH", state="closed")
        for ref in ih.rest_list(f"repos/{sb.REPO}/git/matching-refs/heads/probe/{run}-"):
            ih.rest(f"repos/{sb.REPO}/git/{ref['ref']}", "DELETE")
        # Leave main as it was: remove any probe file a merge added.
        try:
            probes = ih.rest_list(f"repos/{sb.REPO}/contents/probes")
        except ih.GhError:  # no probes directory: nothing was merged
            probes = []
        for f in probes:
            if f["name"].startswith(f"{run}-"):
                ih.rest(
                    f"repos/{sb.REPO}/contents/{f['path']}",
                    "DELETE",
                    message="test: remove probe",
                    sha=f["sha"],
                )
        for n in made["issues"]:
            sb.delete_issue(n)
        for n in made["milestones"]:
            sb.delete_milestone(n)


@pytest.mark.github
@pytest.mark.parametrize("name", check_pr.SECTIONS)
def test_ship_refuses_pr_missing_a_section(prs, name):
    proc = prs["checks"][name]
    assert proc.returncode == 1, proc.stdout
    assert proc.stdout.splitlines()[1] == f"  PR body has no non-empty '{name}' section"


@pytest.mark.github
def test_missing_named_evidence_fails(prs):
    proc = prs["checks"]["unnamed"]
    assert proc.returncode == 1, proc.stdout
    assert proc.stdout.splitlines()[1:] == [
        f"  PR Tests section does not name `{NAMED_ID}` from issue #{prs['i1']}"
    ]


@pytest.mark.github
def test_gate_refuses_red_check_in_sandbox(prs):
    """A PR complete in every section but with a failing status on its head is refused."""
    proc = prs["checks"]["red check"]
    assert proc.returncode == 1, proc.stdout
    assert proc.stdout.splitlines()[1:] == ["  status 'probe/red' is failure"]


@pytest.mark.github
def test_one_issue_pr_in_open_milestone_passes(prs):
    proc = prs["checks"]["one of two"]
    assert proc.returncode == 0, proc.stdout


@pytest.mark.github
def test_ship_merges_complete_pr_and_the_merge_closes_the_issue(prs):
    assert prs["checks"]["complete"].returncode == 0, prs["checks"]["complete"].stdout
    number = dict(prs["prs"])["complete"]
    # The commands ship/SKILL.md gives: mark ready, squash with the footers, close the milestone.
    gh("pr", "ready", str(number), "--repo", sb.REPO)
    footers = "\n".join(
        sorted(
            {
                ln
                for c in ih.rest_list(f"repos/{sb.REPO}/pulls/{number}/commits")
                for ln in c["commit"]["message"].splitlines()
                if re.match(r"(?i)^(closes|fixes|resolves) #\d+", ln)
            }
        )
    )
    gh(
        "pr",
        "merge",
        str(number),
        "--repo",
        sb.REPO,
        "--squash",
        "--subject",
        prs["m1"],
        "--body",
        f"Probe ship.\n\n{footers}",
        "--delete-branch",
    )
    merged = ih.rest(f"repos/{sb.REPO}/pulls/{number}")
    assert merged["merged"] is True
    # GitHub closes the referenced issue asynchronously after the merge.
    closed = []
    for _ in range(15):
        events = ih.rest_list(f"repos/{sb.REPO}/issues/{prs['i1']}/events")
        closed = [e for e in events if e["event"] == "closed"]
        if closed:
            break
        time.sleep(2)
    assert sb.issue(prs["i1"])["state"] == "closed"
    # GitHub no longer puts the merge commit on the closed event (commit_id is null,
    # checked 2026-12-05); one close, no earlier than the merge, is what remains.
    assert len(closed) == 1 and closed[0]["created_at"] >= merged["merged_at"]
    # ship's last step: the milestone and its parent close once no sub-issue is open.
    close = subprocess.run(
        [sys.executable, str(Path(cm.__file__)), "--repo", sb.REPO],
        capture_output=True,
        text=True,
    )
    assert close.returncode == 2  # --milestone is required
    out = subprocess.run(
        [sys.executable, str(Path(cm.__file__)), "--repo", sb.REPO, "--milestone"]
        + [str(prs["m1_number"])],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert out.strip() == f"closed milestone '{prs['m1']}', parent #{prs['parent']}"
    assert ih.rest(f"repos/{sb.REPO}/milestones/{prs['m1_number']}")["state"] == "closed"
    assert sb.issue(prs["parent"])["state"] == "closed"
