"""next-issue's selection skips shipped, blocked and claimed issues, in plan order.

The previous rule took the lowest-numbered open issue, so two sessions on one
milestone took the same issue, and a session could start an issue whose
blocker had not landed. Unit tests run `choose` on records in the shape of the
GraphQL query; the `github` tests run the script against the sandbox.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import sandbox as sb
import select_issue as si

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
PLANS = Path(__file__).parent / "fixtures" / "plans"


def record(number, plan, *, blockers=(), status="Todo", claims=()):
    footer = f"---\n\n**Plan reference**: `p.md` - Issue {plan} in milestone `m`."
    return {
        "number": number,
        "title": f"issue {plan}",
        "body": f"<!-- plan-issues -->\nbody\n\n{footer}",
        "blockedBy": {"nodes": [{"number": n, "state": s} for n, s in blockers]},
        "comments": {
            "nodes": [
                {"body": f"{si.CLAIM_MARKER}\nclaimed by {who}", "createdAt": at}
                for who, at in claims
            ]
        },
        "projectItems": {"nodes": [{"id": "I", "fieldValueByName": {"name": status}}]},
    }


def pick(issues, shipped=(), who=None):
    chosen, _ = si.choose(issues, set(shipped), NOW, who)
    return chosen and chosen["number"]


RECENT = (NOW - timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
OLD = (NOW - timedelta(hours=5)).isoformat().replace("+00:00", "Z")


def test_plan_order_not_issue_number():
    assert pick([record(31, 2), record(40, 1)]) == 40


def test_skips_claimed_unit():
    claimed = record(20, 1, status="In Progress", claims=[("mac claude s1", RECENT)])
    assert pick([claimed, record(21, 2)]) == 21


def test_own_claim_is_resumed():
    claimed = record(20, 1, status="In Progress", claims=[("mac claude s1", RECENT)])
    assert pick([claimed, record(21, 2)], who="mac claude s1") == 20


def test_stale_claim_is_taken_over():
    claimed = record(20, 1, status="In Progress", claims=[("mac claude s1", OLD)])
    assert pick([claimed, record(21, 2)]) == 20


def test_skips_blocked_unit():
    assert pick([record(20, 1, blockers=[(25, "OPEN")]), record(21, 2)]) == 21


def test_blocker_shipped_on_the_branch_unblocks():
    """Every issue of a milestone merges in one PR, so its blockers stay open until then."""
    issues = [record(20, 1), record(21, 2, blockers=[(20, "OPEN")])]
    assert pick(issues, shipped={20}) == 21


def test_closed_blocker_unblocks():
    assert pick([record(21, 2, blockers=[(20, "CLOSED")])]) == 21


def test_nothing_selectable_names_each_reason():
    issues = [record(20, 1), record(21, 2, blockers=[(20, "OPEN")])]
    chosen, skipped = si.choose(issues, {20}, NOW)
    assert chosen["number"] == 21
    chosen, skipped = si.choose(issues, {20, 21}, NOW)
    assert chosen is None
    assert [r for _, r in skipped] == ["already committed on the branch"] * 2


# --------------------------------------------------------------------------- sandbox


SCRIPT = Path(si.__file__)


def select(milestone: str, *flags: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--repo",
            sb.REPO,
            "--milestone",
            milestone,
            "--json",
            *flags,
        ],
        capture_output=True,
        text=True,
    )
    return proc.returncode, json.loads(proc.stdout) if proc.stdout.strip() else {}


@pytest.fixture(scope="module")
def milestone():
    import test_materialize as tm

    title = f"sandbox {sb.token()} - selection probe"
    try:
        proc = tm.apply(PLANS / "select.md", title)
        assert proc.returncode == 0, proc.stderr
        subs = {
            i["title"]: i["number"] for i in sb.milestone_issues(title) if "Selection" in i["title"]
        }
        yield {
            "title": title,
            "numbers": [subs[f"Selection probe {w}"] for w in ("one", "two", "three")],
        }
    finally:
        tm.cleanup(title)


@pytest.mark.github
def test_skips_claimed(milestone):
    one, two, _ = milestone["numbers"]
    code, out = select(milestone["title"], "--claim", "--who", "session-a")
    assert (code, out["pick"]["number"]) == (0, one)
    assert out["claimed_on"] == [sb.PROJECT_TITLE]
    code, out = select(milestone["title"], "--who", "session-b")
    assert (code, out["pick"]["number"]) == (0, two)
    code, out = select(milestone["title"], "--who", "session-a")
    assert out["pick"]["number"] == one  # a session resumes its own claim


@pytest.mark.github
def test_skips_blocked(milestone):
    one, two, three = milestone["numbers"]
    select(milestone["title"], "--claim", "--who", "session-a")  # one, or kept if already claimed
    code, out = select(milestone["title"], "--claim", "--who", "session-b")
    assert out["pick"]["number"] == two
    code, out = select(milestone["title"], "--who", "session-c")
    assert code == 3 and out["pick"] is None
    reasons = {s["number"]: s["reason"] for s in out["skipped"]}
    assert reasons[three] == f"blocked by #{one}"
