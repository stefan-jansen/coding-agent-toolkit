"""next-issue's selection takes the first ready issue in plan order, and claims it with a branch.

The previous rule took the lowest-numbered open issue: two sessions on one milestone
took the same issue, and a session could start an issue whose blocker had not landed.
Unit tests run `choose` on records shaped like the REST responses; the `github` tests
run the script against the sandbox, claiming through a real clone.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import issue_hygiene as ih
import pytest
import sandbox as sb
import select_issue as si

PLANS = Path(__file__).parent / "fixtures" / "plans"
SCRIPT = Path(si.__file__)


def record(number, plan):
    footer = f"---\n\n**Plan reference**: `p.md` - Issue {plan} in milestone `m`."
    return {"number": number, "title": f"issue {plan}", "body": f"body\n\n{footer}"}


def claim_pr(who):
    return {"number": 99, "body": f"Closes #1.\n\n{si.CLAIM_MARKER}\nclaimed by {who}\n"}


def pick(issues, blockers=None, branches=(), prs=None, who=None):
    chosen, own, _ = si.choose(issues, blockers or {}, set(branches), prs or {}, who)
    return chosen and (chosen["number"], own)


def test_plan_order_not_issue_number():
    assert pick([record(31, 2), record(40, 1)]) == (40, False)


def test_skips_claimed_unit():
    issues = [record(20, 1), record(21, 2)]
    prs = {"issue-20": claim_pr("mac claude s1")}
    assert pick(issues, branches={"issue-20"}, prs=prs) == (21, False)


def test_own_claim_is_resumed_first():
    issues = [record(20, 1), record(21, 2)]
    prs = {"issue-21": claim_pr("mac claude s1")}
    assert pick(issues, branches={"issue-21"}, prs=prs, who="mac claude s1") == (21, True)


def test_branch_without_pr_still_counts_as_claimed():
    """A session can die between the push and the PR; its branch alone holds the claim."""
    _, _, skipped = si.choose([record(20, 1)], {}, {"issue-20"}, {})
    assert skipped[0][1] == "branch issue-20 exists"


def test_skips_blocked_unit():
    issues = [record(20, 1), record(21, 2)]
    blockers = {20: [{"number": 25, "state": "open"}]}
    assert pick(issues, blockers) == (21, False)


def test_closed_blocker_unblocks():
    assert pick([record(21, 2)], {21: [{"number": 20, "state": "closed"}]}) == (21, False)


def test_parent_is_never_picked():
    parent = {"number": 19, "title": "p", "body": si.PARENT_MARKER + "\nobjective"}
    assert pick([parent]) is None


# --------------------------------------------------------------------------- sandbox


def run(checkout: Path, *flags: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--repo", sb.REPO, "--checkout", str(checkout), "--json"]
        + list(flags),
        capture_output=True,
        text=True,
    )
    assert proc.returncode in (0, 3), proc.stderr
    return proc.returncode, json.loads(proc.stdout)


def release(numbers) -> None:
    """Close each claim PR and delete each issue-<N> branch the tests created."""
    for pr in ih.rest_list(f"repos/{sb.REPO}/pulls?state=open&per_page=100"):
        if pr["head"]["ref"] in {si.branch(n) for n in numbers}:
            ih.rest(f"repos/{sb.REPO}/pulls/{pr['number']}", "PATCH", state="closed")
    for n in numbers:
        try:
            ih.rest(f"repos/{sb.REPO}/git/refs/heads/{si.branch(n)}", "DELETE")
        except ih.GhError:
            pass


def claim_prs(number: int) -> list[dict]:
    return [
        p
        for p in ih.rest_list(f"repos/{sb.REPO}/pulls?state=open&per_page=100")
        if p["head"]["ref"] == si.branch(number)
    ]


@pytest.fixture(scope="module")
def clone(tmp_path_factory):
    path = tmp_path_factory.mktemp("sandbox")
    subprocess.run(
        ["gh", "repo", "clone", sb.REPO, str(path), "--", "-q", "--depth", "1"], check=True
    )
    return path


@pytest.fixture(scope="module")
def milestone(clone):
    import test_materialize as tm

    title = f"sandbox {sb.token()} - selection probe"
    numbers = []
    try:
        proc = tm.apply(PLANS / "select.md", title)
        assert proc.returncode == 0, proc.stderr
        subs = {i["title"]: i["number"] for i in sb.milestone_issues(title)}
        numbers = [subs[f"Selection probe {w}"] for w in ("one", "two", "three")]
        for _ in range(30):  # REST lists new issues a few seconds after GraphQL does
            _, out = run(clone, "--milestone", title)
            if out["pick"] and out["pick"]["number"] == numbers[0]:
                break
            time.sleep(2)
        yield {"title": title, "numbers": numbers}
    finally:
        release(numbers)
        tm.cleanup(title)


@pytest.mark.github
def test_skips_claimed(clone, milestone):
    one, two, _ = milestone["numbers"]
    code, out = run(clone, "--milestone", milestone["title"], "--claim", "--who", "session-a")
    assert (code, out["pick"]["number"], out["resumed"]) == (0, one, False)
    assert len(claim_prs(one)) == 1
    code, out = run(clone, "--milestone", milestone["title"], "--who", "session-b")
    assert out["pick"]["number"] == two
    code, out = run(clone, "--milestone", milestone["title"], "--claim", "--who", "session-a")
    assert (out["pick"]["number"], out["resumed"]) == (one, True)
    assert len(claim_prs(one)) == 1  # resuming opens no second PR


@pytest.mark.github
def test_skips_blocked(clone, milestone):
    one, two, three = milestone["numbers"]
    run(clone, "--milestone", milestone["title"], "--claim", "--who", "session-a")
    code, out = run(clone, "--milestone", milestone["title"], "--claim", "--who", "session-b")
    assert out["pick"]["number"] == two
    code, out = run(clone, "--milestone", milestone["title"], "--who", "session-c")
    assert code == 3 and out["pick"] is None
    reasons = {s["number"]: s["reason"] for s in out["skipped"]}
    assert reasons[three] == f"blocked by #{one}"


@pytest.mark.github
def test_concurrent_claims_one_wins(clone, tmp_path):
    """Two sessions read the same state, then both claim: one branch, one PR, one winner.

    Both decide from one snapshot taken before either pushes, which is the race two
    processes started together can hit; the loser must detect it at the push.
    """
    number = sb.gh_issue_create(f"sandbox {sb.token()} - claim race", "race probe")
    second = tmp_path / "second"
    subprocess.run(["git", "clone", "-q", "--depth", "1", str(clone), str(second)], check=True)
    url = subprocess.run(
        ["git", "-C", str(clone), "remote", "get-url", "origin"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    subprocess.run(["git", "-C", str(second), "remote", "set-url", "origin", url], check=True)
    try:
        for _ in range(15):  # REST serves a new issue a few seconds after creation
            snapshot = si.load(sb.REPO, None, number, clone)
            if snapshot[0]:
                break
            time.sleep(2)
        winner = si.claim_first(sb.REPO, clone, "racer-a", snapshot)
        loser = si.claim_first(sb.REPO, second, "racer-b", snapshot)
        assert winner[0]["number"] == number and winner[2] is not None
        assert loser[0] is None
        assert [(i["number"], r) for i, r in loser[3]] == [
            (number, "claimed by another session during this run")
        ], loser[3]
        assert [si.claimant(p) for p in claim_prs(number)] == ["racer-a"]
    finally:
        release([number])
        sb.delete_issue(number)


@pytest.mark.github
def test_claim_goes_to_the_github_remote_when_origin_is_a_mirror(clone, tmp_path):
    """A checkout whose `origin` is a local mirror claims on GitHub, where other machines see it."""
    number = sb.gh_issue_create(f"sandbox {sb.token()} - mirror origin", "remote probe")
    mirror = tmp_path / "mirror"
    subprocess.run(["git", "clone", "-q", "--depth", "1", str(clone), str(mirror)], check=True)
    url = subprocess.run(
        ["git", "-C", str(clone), "remote", "get-url", "origin"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    subprocess.run(["git", "-C", str(mirror), "remote", "add", "github", url], check=True)
    try:
        for _ in range(15):
            snapshot = si.load(sb.REPO, None, number, mirror)
            if snapshot[0]:
                break
            time.sleep(2)
        pick = si.claim_first(sb.REPO, mirror, "mirror-session", snapshot)
        assert pick[0]["number"] == number
        assert [si.claimant(p) for p in claim_prs(number)] == ["mirror-session"]
    finally:
        release([number])
        sb.delete_issue(number)


@pytest.mark.github
def test_an_issue_closed_after_the_listing_is_not_claimed(clone):
    """In the Codex trial run the REST list still showed an issue open seconds after its PR
    merged, and next-issue claimed it again: a second branch and an empty PR."""
    number = sb.gh_issue_create(f"sandbox {sb.token()} - closed after listing", "stale probe")
    try:
        for _ in range(15):
            snapshot = si.load(sb.REPO, None, number, clone)
            if snapshot[0]:
                break
            time.sleep(2)
        ih.rest(f"repos/{sb.REPO}/issues/{number}", "PATCH", state="closed")
        pick, own, pr, skipped = si.claim_first(sb.REPO, clone, "stale-session", snapshot)
        assert pick is None and pr is None
        assert claim_prs(number) == []
    finally:
        release([number])
        sb.delete_issue(number)
