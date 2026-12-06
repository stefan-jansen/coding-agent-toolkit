"""The merge guard refuses, in any Claude session, a PR merge that ship's gate refuses.

The command forms come from the Bash merges in Claude transcripts of 2026-09 to
2026-12; the non-merges are the texts in those transcripts that mention a merge
without running one. The GitHub tests run the hook on real sandbox PRs.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import issue_hygiene as ih
import merge_guard as mg
import pytest
import sandbox as sb
from pr_probe import ISSUE_BODY, NAMED_ID, name_tests, open_pr, render

SCRIPT = Path(mg.__file__)

MERGES = [
    ("gh pr merge 12 --squash --delete-branch 2>&1", [(None, "12")]),
    ("gh pr merge 12 --merge", [(None, "12")]),
    ("gh pr merge 12 -R o/r --merge --match-head-commit $H", [("o/r", "12")]),
    ('gh pr merge 12 --repo o/r --merge --match-head-commit "$SHA" >/dev/null', [("o/r", "12")]),
    (
        "gh pr merge 12 --merge --match-head-commit"
        " $(gh pr view 12 --json headRefOid --jq .headRefOid) 2>&1",
        [(None, "12")],
    ),
    ('case "$s" in *OK*) gh pr merge 12 --merge --match-head-commit $H ;; esac', [(None, "12")]),
    ("if true; then gh pr merge 12 -R $R --merge --match-head-commit abc1; fi", [("$R", "12")]),
    ('gh pr merge 12 --repo o/web --squash --subject "feat: x (#12)"', [("o/web", "12")]),
    ("gh pr merge --squash --delete-branch 2>&1", [(None, None)]),
    ("gh pr merge docs/weekly --squash --delete-branch 2>&1", [(None, "docs/weekly")]),
    ("gh pr merge --repo o/web codex/consent --squash 2>&1", [("o/web", "codex/consent")]),
    ("timeout 60 gh pr merge $N --squash --delete-branch 2>&1", [(None, "$N")]),
    ("for n in 3 4; do gh pr merge $n --squash --delete-branch 2>&1; done", [(None, "$n")]),
    ("gh pr merge 12 -R o/r --merge --auto --match-head-commit abc1", [("o/r", "12")]),
    ("gh api -X PUT repos/o/r/pulls/12/merge -f merge_method=merge -q .merged", [("o/r", "12")]),
    (
        "gh api -X PUT $R/pulls/12/merge -f merge_method=squash -f sha=$(git rev-parse HEAD)",
        [("$R", "12")],
    ),
    ("m() { gh api -X PUT $R/pulls/$N/merge -f merge_method=squash -q .sha; }", [("$R", "$N")]),
    ("gh api --method PUT repos/{owner}/{repo}/pulls/12/merge", [(None, "12")]),
    (
        "gh pr merge 1 -R o/r --squash && gh pr merge 2 -R o/r --squash",
        [("o/r", "1"), ("o/r", "2")],
    ),
]

NOT_MERGES = [
    "gh pr view 12 --json mergeable,mergeStateStatus",
    "git merge main",
    "git -C /x merge --ff-only origin/main",
    'git commit -m "ship: run gh pr merge 12 only after the gate"',
    "grep -c 'gh pr merge' log.txt",
    "python3 -c \"import re; print(re.search(r'gh pr merge', 'x'))\"",
    "git commit -F - <<'EOF'\nfix: guard\n\ngh pr merge 12 --squash\nEOF\ngit push",
    "gh api repos/o/r/pulls/12/merge",  # GET: is it merged?
    "gh pr list --json number,mergeable",
    "echo gh pr merge 12",
]


@pytest.mark.parametrize("command,expected", MERGES, ids=range(len(MERGES)))
def test_every_recorded_merge_form_is_recognised(command, expected):
    assert [(m.repo, m.pr) for m in mg.merges(command, "/w")] == expected


@pytest.mark.parametrize("command", NOT_MERGES)
def test_text_that_only_mentions_a_merge_is_not_one(command):
    assert mg.merges(command, "/w") == []


def test_cd_before_the_merge_sets_the_checkout():
    assert mg.merges("cd ~/repo && gh pr merge 3", "/w")[0].cwd == str(Path.home() / "repo")


def hook(command: str, cwd: str = "/w") -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}


def test_commands_that_do_not_merge_make_no_github_call(monkeypatch):
    def no_github(*args, **kwargs):
        raise AssertionError(f"GitHub called: {args}")

    monkeypatch.setattr(mg.subprocess, "run", no_github)
    monkeypatch.setattr(ih, "gh", no_github)
    for command in NOT_MERGES + ["ls", "uv run pytest -q"]:
        assert mg.decide(hook(command)) is None


def test_a_merge_the_guard_cannot_resolve_is_denied(monkeypatch):
    monkeypatch.setattr(ih, "gh", lambda *a, **k: pytest.fail("GitHub called"))
    reason = mg.decide(hook("gh pr merge $N -R o/r --squash"))
    assert "write the repo and PR number literally" in reason


def test_guard_and_ship_give_one_verdict_on_checks(monkeypatch):
    """Fails if merge_guard judges checks with its own copy instead of check_pr's gate:
    a second copy drifts, as merge_guard's did from the gate ship runs before 1.10.0."""
    checks = {"check_runs": [], "statuses": [{"context": "ci/lint", "state": "failure"}]}
    pr = {"body": name_tests(render(7)), "commits": [], "head_sha": "abc", "checks": checks}
    issues = [{"number": 7, "body": ISSUE_BODY}]
    monkeypatch.setattr(mg, "resolve", lambda merge: ("o/r", 5))
    monkeypatch.setattr(mg.check_pr, "fetch", lambda repo, n: (pr, issues))
    assert mg.problems_for(mg.Merge("o/r", "5", "/w")) == ["o/r#5: status 'ci/lint' is failure"]
    assert mg.check_pr.gate(pr, issues) == ["status 'ci/lint' is failure"]


# --- GitHub: the hook on real PRs ------------------------------------------------


def run_hook(command: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=json.dumps(hook(command, str(cwd))),
        capture_output=True,
        text=True,
        check=True,
    )


@pytest.fixture(scope="module")
def guarded():
    run = sb.token()
    title = f"sandbox {run} - merge guard"
    made = {"issues": [], "milestones": [], "prs": {}}
    try:
        made["milestones"].append(sb.create_milestone(title, None))
        issue = sb.gh_issue_create(f"{run} guarded issue", ISSUE_BODY, milestone=title)
        made["issues"].append(issue)
        made["issue"] = issue
        made["prs"]["unnamed"] = open_pr(run, 0, title, render(issue), [issue])
        made["prs"]["complete"] = open_pr(run, 1, title, name_tests(render(issue)), [issue])
        yield made
    finally:
        for n in made["prs"].values():
            if ih.rest(f"repos/{sb.REPO}/pulls/{n}")["state"] == "open":
                ih.rest(f"repos/{sb.REPO}/pulls/{n}", "PATCH", state="closed")
        for ref in ih.rest_list(f"repos/{sb.REPO}/git/matching-refs/heads/probe/{run}-"):
            ih.rest(f"repos/{sb.REPO}/git/{ref['ref']}", "DELETE")
        try:
            probes = ih.rest_list(f"repos/{sb.REPO}/contents/probes")
        except ih.GhError:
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
def test_merge_guard_denies_failing_pr(guarded, tmp_path):
    n = guarded["prs"]["unnamed"]
    out = run_hook(f"gh pr merge {n} -R {sb.REPO} --squash 2>&1", tmp_path).stdout
    decision = json.loads(out)["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    assert (
        f"does not name `{NAMED_ID}` from issue #{guarded['issue']}"
        in (decision["permissionDecisionReason"])
    )


@pytest.mark.github
def test_merge_guard_allows_complete_pr(guarded, tmp_path):
    n = guarded["prs"]["complete"]
    command = f"gh pr merge {n} -R {sb.REPO} --squash --delete-branch"
    assert run_hook(command, tmp_path).stdout == ""
    subprocess.run(["gh", "pr", "ready", str(n), "-R", sb.REPO], check=True, capture_output=True)
    subprocess.run(command.split(), check=True, capture_output=True)
    assert ih.rest(f"repos/{sb.REPO}/pulls/{n}")["merged"] is True
