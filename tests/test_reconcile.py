"""reconcile.py reports each contradictory lifecycle state with its R-number and writes nothing.

The integration test (marker `github`) seeds one violation per invariant in the sandbox,
next to a near miss for each that must not be reported, and runs the script. Unit tests
replay the GraphQL pages recorded from that seeding (tests/fixtures/reconcile_recorded.json).
Record them again with
`RECONCILE_RECORD=tests/fixtures/reconcile_recorded.json uv run pytest -m github -k reconcile`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import issue_hygiene as ih
import pytest
import reconcile as rc
import sandbox as sb

SCRIPT = Path(rc.__file__)
FIXTURE = Path(__file__).parent / "fixtures" / "reconcile_recorded.json"
OP = re.compile(r"query\s+(\w+)")

# Seeded objects whose numbers are only known at run time. Violations name their rule.
VIOLATIONS = ("R2", "R3", "R4", "R5", "R6-due", "R6-done", "R9", "R11")


def wait_for_state(number: int, state: str, timeout: float = 90) -> None:
    end = time.time() + timeout
    while sb.issue(number)["state"] != state:
        if time.time() > end:
            raise TimeoutError(f"{sb.REPO}#{number} never became {state}")
        time.sleep(3)


def seed(tok: str, made: dict) -> dict:
    """Seed every violation and its near miss; return the numbers and names the tests check."""
    iss, prs, branches, ms = made["issues"], made["prs"], made["branches"], made["milestones"]

    def new_issue(name: str, milestone: str | None = None) -> int:
        n = sb.gh_issue_create(f"reconcile {tok} {name}", "seeded", milestone=milestone)
        iss[name] = n
        return n

    def pr(name: str, branch: str, closes: list[int], *, draft=False, at=None) -> int:
        sb.branch_with_commit(branch, f"reconcile/{tok}-{name}.txt", at)
        branches.append(branch)
        body = "\n".join(f"Closes #{n}." for n in closes)
        prs[name] = sb.open_pr(branch, f"reconcile {tok} {name}", body, draft=draft)
        return prs[name]

    old = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")

    # R2: a claim whose head commit is three days old; near miss: a claim pushed now.
    q = new_issue("quiet-claim")
    pr("quiet-claim", f"issue-{q}", [q], draft=True, at=old)
    f = new_issue("fresh-claim")
    pr("fresh-claim", f"issue-{f}", [f], draft=True)

    # R3: merged PR whose closing issue was reopened; near miss: merged, issue stays closed.
    m = new_issue("merged-open")
    h = new_issue("merged-closed")
    for name, n in (("merged-open", m), ("merged-closed", h)):
        sb.merge_pr(pr(name, f"reconcile-{tok}-{name}", [n]))
        wait_for_state(n, "closed")
    sb.reopen_issue(m)

    # R4: closed as completed with no PR; near miss: closed as not planned.
    c = new_issue("completed-no-pr")
    sb.close_issue(c, "completed")
    np_ = new_issue("not-planned")
    sb.close_issue(np_, "not_planned")

    # R5: closed parent with an open sub-issue; near miss: both closed.
    p, k = new_issue("parent-open-child"), new_issue("open-child")
    sb.add_sub_issue(p, k)
    sb.close_issue(p, "not_planned")
    p2, k2 = new_issue("parent-closed-child"), new_issue("closed-child")
    sb.add_sub_issue(p2, k2)
    sb.close_issue(k2, "not_planned")
    sb.close_issue(p2, "not_planned")

    # R6: one milestone past due with an open issue, one whose only issue is closed;
    # near miss: a milestone due next year with an open issue.
    titles = {
        "R6-due": f"reconcile {tok} past",
        "R6-done": f"reconcile {tok} done",
        "current": f"reconcile {tok} current",
    }
    for name, due in (
        ("R6-due", "2025-06-30"),
        ("R6-done", "2027-06-30"),
        ("current", "2027-06-30"),
    ):
        ms.append(sb.create_milestone(titles[name], due))
    new_issue("in-past-milestone", titles["R6-due"])
    done = new_issue("in-done-milestone", titles["R6-done"])
    sb.close_issue(done, "not_planned")
    new_issue("in-current-milestone", titles["current"])

    # R9: two open PRs close one issue; near miss: fresh-claim's single PR.
    d = new_issue("contested")
    pr("contested-a", f"reconcile-{tok}-contested-a", [d])
    pr("contested-b", f"reconcile-{tok}-contested-b", [d])

    # R11: a claim branch of a closed issue; near miss: fresh-claim's branch, issue open.
    g = new_issue("closed-claim")
    sb.close_issue(g, "not_planned")
    sb.branch_with_commit(f"issue-{g}", f"reconcile/{tok}-closed-claim.txt")
    branches.append(f"issue-{g}")

    return {
        "expected": {
            "R2": f"branch issue-{q}",
            "R3": f"PR #{prs['merged-open']}",
            "R4": f"issue #{c}",
            "R5": f"issue #{p}",
            "R6-due": f"milestone '{titles['R6-due']}'",
            "R6-done": f"milestone '{titles['R6-done']}'",
            "R9": f"issue #{d}",
            "R11": f"branch issue-{g}",
        },
        "near_misses": [
            f"branch issue-{f}",
            f"PR #{prs['merged-closed']}",
            f"PR #{prs['fresh-claim']}",
            f"issue #{h}",
            f"issue #{np_}",
            f"issue #{p2}",
            f"issue #{f}",
            f"milestone '{titles['current']}'",
        ],
        "clean": {
            "issues": [f, h, np_, p2, k2, iss["in-current-milestone"]],
            "branches": [f"issue-{f}"],
            "milestones": [titles["current"]],
        },
        "quiet_branch": f"issue-{q}",
    }


def rule_of(name: str) -> str:
    return name.split("-")[0]


def subjects(findings: list[dict]) -> set[tuple[str, str]]:
    return {(f["rule"], f["subject"]) for f in findings}


# --------------------------------------------------------------------------- integration


@pytest.fixture(scope="module")
def seeded():
    tok = sb.token()
    made: dict = {"issues": {}, "prs": {}, "branches": [], "milestones": []}
    try:
        seeds = seed(tok, made)
        recorded: list[dict] = []
        real = ih.graphql

        def recording(query, **variables):
            data = real(query, **variables)
            recorded.append(
                {"op": OP.search(query).group(1), "after": variables.get("after"), "data": data}
            )
            return data

        ih.graphql = recording
        try:
            now = ih.now_utc()
            snaps = rc.load(sb.REPO, None)
        finally:
            ih.graphql = real
        if os.environ.get("RECONCILE_RECORD"):
            payload = {"now": now, "repo": sb.REPO, "seeds": seeds, "pages": recorded}
            Path(os.environ["RECONCILE_RECORD"]).write_text(json.dumps(payload, indent=1) + "\n")
        code, report = sb.run_json([sys.executable, str(SCRIPT), "--repo", sb.REPO, "--json"])
        assert code == 0, report
        yield {"seeds": seeds, "report": report, "snaps": snaps}
    finally:
        for n in made["prs"].values():
            sb.close_pr(n)
        for b in made["branches"]:
            sb.delete_branch(b)
        for n in made["issues"].values():
            sb.delete_issue(n)
        for n in made["milestones"]:
            sb.delete_milestone(n)


@pytest.mark.github
def test_reconcile_sandbox_seeded(seeded):
    got = subjects(seeded["report"]["findings"])
    for name, subject in seeded["seeds"]["expected"].items():
        assert (rule_of(name), subject) in got, name
    reported = {s for _, s in got}
    assert not reported & set(seeded["seeds"]["near_misses"])


# --------------------------------------------------------------------------- unit (replay)


def replay_pages() -> dict:
    rec = json.loads(FIXTURE.read_text())
    return rec, {(p["op"], p["after"]): p["data"] for p in rec["pages"]}


@pytest.fixture
def recorded(monkeypatch):
    rec, pages = replay_pages()
    monkeypatch.setattr(
        ih, "graphql", lambda query, **v: pages[(OP.search(query).group(1), v.get("after"))]
    )
    rec["snaps"] = rc.load(rec["repo"], None)
    rec["now_dt"] = ih.parse_time(rec["now"])
    return rec


def findings_at(rec: dict, now: datetime | None = None) -> set[tuple[str, str]]:
    return subjects(rc.detect(rec["snaps"], now or rec["now_dt"]))


@pytest.mark.parametrize("name", VIOLATIONS)
def test_replay_reports_each_seeded_violation(recorded, name):
    assert (rule_of(name), recorded["seeds"]["expected"][name]) in findings_at(recorded)


def test_replay_reports_no_near_miss(recorded):
    reported = {s for _, s in findings_at(recorded)}
    assert not reported & set(recorded["seeds"]["near_misses"])


def test_clean_payload_reports_nothing(recorded):
    """The near misses alone: a fresh claim, a merged PR with its issue closed, a closed
    parent with a closed child, an issue closed as not planned, a milestone due next year."""
    clean = recorded["seeds"]["clean"]
    keep = set(clean["issues"])
    (snap,) = recorded["snaps"]
    only = {
        "repo": snap["repo"],
        "issues": [i for i in snap["issues"] if i["number"] in keep],
        "pullRequests": [
            p
            for p in snap["pullRequests"]
            if {i["number"] for i in p["closingIssuesReferences"]["nodes"]} & keep
        ],
        "refs": [r for r in snap["refs"] if r["name"] in clean["branches"]],
        "milestones": [m for m in snap["milestones"] if m["title"] in clean["milestones"]],
    }
    assert only["issues"] and only["pullRequests"] and only["refs"] and only["milestones"]
    assert rc.detect([only], recorded["now_dt"]) == []


def quiet_commit_time(rec: dict) -> datetime:
    (snap,) = rec["snaps"]
    ref = next(r for r in snap["refs"] if r["name"] == rec["seeds"]["quiet_branch"])
    return ih.parse_time(ref["target"]["committedDate"])


def test_quiet_claim_counts_24_hours_from_the_head_commit(recorded):
    seen = recorded["seeds"]["expected"]["R2"]
    t0 = quiet_commit_time(recorded)
    assert ("R2", seen) not in findings_at(recorded, t0 + timedelta(hours=23))
    assert ("R2", seen) in findings_at(recorded, t0 + timedelta(hours=25))


# --------------------------------------------------------------------------- no writes

GH_STUB = r"""#!/usr/bin/env python3
import json, os, re, sys
args = sys.argv[1:]
with open(os.environ["GH_STUB_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
fields = dict(a.split("=", 1) for a in args if "=" in a)
flag = "-X" if "-X" in args else "--method" if "--method" in args else None
method = args[args.index(flag) + 1] if flag else "GET"
query = fields.get("query", "")
if method.upper() != "GET" or query.lstrip().startswith("mutation") or args[:1] != ["api"]:
    sys.stderr.write("write refused: " + " ".join(args) + "\n")
    sys.exit(1)
pages = json.load(open(os.environ["GH_STUB_PAGES"]))["pages"]
op = re.search(r"query\s+(\w+)", query).group(1)
after = fields.get("after")
data = next(p["data"] for p in pages if p["op"] == op and p["after"] == after)
print(json.dumps({"data": data}))
"""


def test_reconcile_makes_no_write_call(tmp_path):
    """Runs the script against a `gh` that answers recorded queries and refuses any POST,
    PATCH, PUT, DELETE or GraphQL mutation; a write makes the run exit 2."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "gh"
    stub.write_text(GH_STUB)
    stub.chmod(0o755)
    log = tmp_path / "gh.log"
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GH_STUB_LOG": str(log),
        "GH_STUB_PAGES": str(FIXTURE),
    }
    rec = json.loads(FIXTURE.read_text())
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--repo", rec["repo"], "--json", "--now", rec["now"]],
        capture_output=True,
        text=True,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(calls) == len(rec["pages"])
    assert json.loads(proc.stdout)["counts"]["R9"] >= 1


def test_backlog_report_carries_the_findings(recorded, monkeypatch, capsys):
    """plan-issues and ship print reconcile's findings through `backlog_review.py report`."""
    import backlog_review as br

    monkeypatch.setattr(ih, "load", lambda repo, project: [])
    monkeypatch.setattr(rc, "load", lambda repo, project: recorded["snaps"])
    contested = recorded["seeds"]["expected"]["R9"]
    args = ["report", "--repo", recorded["repo"], "--now", recorded["now"]]

    assert br.main(args) == 0
    md = capsys.readouterr().out
    assert "\n## reconciliation (" in md
    section = md.split("\n### R9 ")[1].split("\n### ")[0]
    assert f"{contested}:" in section

    assert br.main([*args, "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)["reconcile"]
    assert ("R9", contested) in subjects(rep["findings"])
    assert rep["counts"]["R9"] >= 1
