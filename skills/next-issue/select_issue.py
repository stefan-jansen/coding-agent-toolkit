#!/usr/bin/env python3
"""Pick the next ready issue and optionally claim it with a branch.

    select_issue.py --repo <owner/name> (--milestone <title> | --issue <N>)
                    [--claim --who <text>] [--checkout <path>] [--json]

Ready means open, not a legacy plan parent, every "blocked by" issue closed, and no
`issue-<N>` branch on the remote. The pick is the first ready issue in plan order (the
`Issue N` of its Plan reference footer, else its GitHub number). An issue whose open
claim PR names `--who` is this session's own and is returned before any ready issue,
so a resumed session continues its work.

`--claim` pushes branch `issue-<N>` from the default branch with one empty commit
`claim #<N> by <who>`, without force, then opens a draft PR that closes the issue
(a plain PR where the plan has no drafts). Git rejects the push when the branch
already exists, so of two concurrent claims exactly one wins; the loser tries the
next ready issue. git and REST only: no GraphQL, no Project writes.

Exit 0 with a pick, 3 when nothing is ready (each open issue is listed with the
reason), 2 on a usage, git or `gh` error.

Stdlib plus `gh`. Reuses ../backlog-review/issue_hygiene.py by relative path.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backlog-review"))

import issue_hygiene as ih  # noqa: E402
from issue_hygiene import GhError  # noqa: E402

PARENT_MARKER = ih.PARENT_MARKER
CLAIM_MARKER = "<!-- next-issue:claim -->"
PLAN_NUMBER = re.compile(r"\*\*Plan reference\*\*: .* - Issue (\d+) in milestone")
LOST = "claimed by another session during this run"
CLAIMED_BY = re.compile(r"^claimed by (.+)$", re.MULTILINE)


def branch(number: int) -> str:
    return f"issue-{number}"


def plan_number(issue: dict) -> int:
    m = PLAN_NUMBER.search(issue.get("body") or "")
    return int(m.group(1)) if m else issue["number"]


def claimant(pr: dict | None) -> str | None:
    if pr is None or CLAIM_MARKER not in (pr.get("body") or ""):
        return None
    m = CLAIMED_BY.search(pr["body"])
    return m.group(1).strip() if m else None


def skip_reason(issue: dict, blockers: list[dict], branches: set[str], pr: dict | None) -> str:
    """Why `issue` is not ready, or "" when it is."""
    if PARENT_MARKER in (issue.get("body") or ""):
        return "parent issue from an earlier plan-issues; closes with the milestone"
    still_open = sorted(b["number"] for b in blockers if b["state"] == "open")
    if still_open:
        return "blocked by " + ", ".join(f"#{n}" for n in still_open)
    if branch(issue["number"]) in branches:
        who = claimant(pr)
        return f"claimed by {who}" if who else f"branch {branch(issue['number'])} exists"
    return ""


def choose(
    issues: list[dict],
    blockers: dict[int, list[dict]],
    branches: set[str],
    prs: dict[str, dict],
    who: str | None = None,
) -> tuple[dict | None, bool, list[tuple[dict, str]]]:
    """(pick, is_own_claim, skipped): this session's claim first, else the first ready issue."""
    ordered = sorted(issues, key=lambda i: (plan_number(i), i["number"]))
    if who:
        for issue in ordered:
            if claimant(prs.get(branch(issue["number"]))) == who:
                return issue, True, []
    skipped = []
    for issue in ordered:
        pr = prs.get(branch(issue["number"]))
        reason = skip_reason(issue, blockers.get(issue["number"], []), branches, pr)
        if not reason:
            return issue, False, skipped
        skipped.append((issue, reason))
    return None, False, skipped


def git(checkout: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(checkout), *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise GhError(f"git {' '.join(args[:2])}: {proc.stderr.strip()}")
    return proc.stdout.strip()


def github_remote(checkout: Path, repo: str) -> str:
    """The checkout's remote for `repo` on GitHub; `origin` can be a fork or a local mirror."""
    url = re.compile(rf"github\.com[:/]{re.escape(repo)}(?:\.git)?/?$", re.IGNORECASE)
    for line in git(checkout, "remote", "-v").splitlines():
        name, address = line.split()[:2]
        if url.search(address):
            return name
    raise GhError(f"no remote of {checkout} points at github.com/{repo}")


def remote_branches(checkout: Path, repo: str) -> set[str]:
    out = git(checkout, "ls-remote", "--heads", github_remote(checkout, repo), "issue-*")
    return {line.split("refs/heads/", 1)[1] for line in out.splitlines() if "refs/heads/" in line}


def open_issues(repo: str, milestone: str | None, number: int | None) -> list[dict]:
    if number is not None:
        issue = ih.rest(f"repos/{repo}/issues/{number}")
        return [issue] if issue["state"] == "open" else []
    found = [
        m
        for m in ih.rest_list(f"repos/{repo}/milestones?state=open&per_page=100")
        if m["title"] == milestone
    ]
    if not found:
        raise SystemExit(f"select_issue: no open milestone titled '{milestone}' in {repo}")
    items = ih.rest_list(
        f"repos/{repo}/issues?milestone={found[0]['number']}&state=open&per_page=100"
    )
    return [i for i in items if "pull_request" not in i]


def load(repo: str, milestone: str | None, number: int | None, checkout: Path):
    issues = open_issues(repo, milestone, number)
    blockers = {
        i["number"]: ih.rest_list(f"repos/{repo}/issues/{i['number']}/dependencies/blocked_by")
        for i in issues
        if PARENT_MARKER not in (i.get("body") or "")
    }
    prs = {
        p["head"]["ref"]: p
        for p in ih.rest_list(f"repos/{repo}/pulls?state=open&per_page=100")
        if p["head"]["ref"].startswith("issue-")
    }
    return issues, blockers, remote_branches(checkout, repo), prs


def push_claim(checkout: Path, repo: str, number: int, who: str) -> bool:
    """Push issue-<N> with one empty claim commit; False when another session holds it."""
    base = ih.rest(f"repos/{repo}")["default_branch"]
    remote = github_remote(checkout, repo)
    git(checkout, "fetch", "-q", remote, base)
    tree = git(checkout, "rev-parse", "FETCH_HEAD^{tree}")
    parent = git(checkout, "rev-parse", "FETCH_HEAD")
    sha = git(checkout, "commit-tree", tree, "-p", parent, "-m", f"claim #{number} by {who}")
    proc = subprocess.run(
        ["git", "-C", str(checkout), "push", "-q", remote, f"{sha}:refs/heads/{branch(number)}"],
        capture_output=True,
        text=True,
    )
    if proc.returncode == 0:
        return True
    if branch(number) in remote_branches(checkout, repo):
        return False
    raise GhError(f"git push {branch(number)}: {proc.stderr.strip()}")


def open_pr(repo: str, issue: dict, who: str) -> tuple[dict, bool]:
    """Open the claim PR, as a draft where the plan allows it; (pr, is_draft)."""
    base = ih.rest(f"repos/{repo}")["default_branch"]
    fields = {
        "title": issue["title"],
        "head": branch(issue["number"]),
        "base": base,
        "body": f"Closes #{issue['number']}.\n\n{CLAIM_MARKER}\nclaimed by {who}\n",
    }
    try:
        return ih.rest(f"repos/{repo}/pulls", "POST", draft=True, **fields), True
    except GhError as exc:
        if "draft" not in str(exc).lower():
            raise
        return ih.rest(f"repos/{repo}/pulls", "POST", **fields), False


def claim_first(repo: str, checkout: Path, who: str, data) -> tuple:
    """(pick, own, pr, skipped): resume this session's claim, else claim the first ready
    issue; on a lost race, record it and try the next."""
    issues, blockers, branches, prs = data
    lost: set[int] = set()
    while True:
        pick, own, skipped = choose(issues, blockers, branches, prs, who)
        skipped = [(i, LOST if i["number"] in lost else r) for i, r in skipped]
        if pick is None or own:
            pr = prs.get(branch(pick["number"])) if pick else None
            return pick, own, pr, skipped
        # The REST issue list lags a close by seconds, so a just-merged issue can still
        # be listed open; read the pick itself before claiming it.
        if ih.rest(f"repos/{repo}/issues/{pick['number']}")["state"] != "open":
            issues = [i for i in issues if i["number"] != pick["number"]]
            continue
        if push_claim(checkout, repo, pick["number"], who):
            pr, _ = open_pr(repo, pick, who)
            return pick, False, pr, skipped
        branches = branches | {branch(pick["number"])}
        lost.add(pick["number"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    scope = ap.add_mutually_exclusive_group(required=True)
    scope.add_argument("--milestone")
    scope.add_argument("--issue", type=int, help="a single-issue plan's issue")
    ap.add_argument("--claim", action="store_true")
    ap.add_argument("--who", help="machine and session id, recorded in the claim")
    ap.add_argument("--checkout", type=Path, default=Path.cwd(), help="git checkout of --repo")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.claim and not args.who:
        ap.error("--claim needs --who")
    try:
        data = load(args.repo, args.milestone, args.issue, args.checkout)
        if args.claim:
            pick, own, pr, skipped = claim_first(args.repo, args.checkout, args.who, data)
        else:
            pick, own, skipped = choose(*data, args.who)
            pr = data[3].get(branch(pick["number"])) if pick else None
    except GhError as exc:
        print(f"select_issue: {exc}", file=sys.stderr)
        return 2
    result = {
        "pick": pick and {"number": pick["number"], "title": pick["title"]},
        "branch": pick and branch(pick["number"]),
        "pr": pr and pr["number"],
        "resumed": own,
        "skipped": [{"number": i["number"], "reason": r} for i, r in skipped],
    }
    if args.json:
        print(json.dumps(result))
    else:
        for issue, reason in skipped:
            print(f"  skip #{issue['number']} {issue['title']}: {reason}")
        if pick:
            how = f"; PR #{pr['number']}" if pr else ""
            print(f"next: #{pick['number']} {pick['title']} (branch {branch(pick['number'])}{how})")
        else:
            print("next: none - no ready open issue")
    return 0 if pick else 3


if __name__ == "__main__":
    sys.exit(main())
