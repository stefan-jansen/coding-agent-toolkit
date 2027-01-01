#!/usr/bin/env python3
"""Pick the next ready issue and optionally claim it with a branch.

    select_issue.py --repo <owner/name> [--code-repo <owner/name>]
                    (--milestone <title> | --issue <N>)
                    [--claim | --open-pr] [--who <text>] [--checkout <path>] [--json]

Claim in plan order by creating issue-<N> in the issue repository. Resume by
claim commit or existing marked PR. After pushing a change, --open-pr names
the same issue and owner and opens the draft in the code repository.

Exit 0 with a pick, 3 when nothing is ready (each open issue is listed with the
reason), 2 on a usage, git or `gh` error.

Use git and REST only. The account's shared GraphQL quota can run out while
other sessions are working, and claims must remain available.

An issue with the line `Waits for: <what>` is skipped until the day after the date at
its end, or until the line is gone (../backlog-review/issue_waits.py).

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
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ship"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_pr  # noqa: E402
import claims  # noqa: E402
import issue_hygiene as ih  # noqa: E402
from claims import branch  # noqa: E402
from issue_hygiene import GhError  # noqa: E402
from issue_waits import awaited  # noqa: E402

PARENT_MARKER = ih.PARENT_MARKER
CLAIM_MARKER = "<!-- next-issue:claim -->"
PLAN_NUMBER = re.compile(r"\*\*Plan reference\*\*: .* - Issue (\d+) in milestone")
LOST = "claimed by another session during this run"
CLAIMED_BY = re.compile(r"^claimed by (.+)$", re.MULTILINE)


def plan_number(issue: dict) -> int:
    m = PLAN_NUMBER.search(issue.get("body") or "")
    return int(m.group(1)) if m else issue["number"]


def claimant(pr: dict | None) -> str | None:
    if pr is None or CLAIM_MARKER not in (pr.get("body") or ""):
        return None
    m = CLAIMED_BY.search(pr["body"])
    return m.group(1).strip() if m else None


def skip_reason(
    issue: dict, blockers: list[dict], branches: dict[str, str | None], pr: dict | None
) -> str:
    """Why `issue` is not ready, or "" when it is."""
    if PARENT_MARKER in (issue.get("body") or ""):
        return "parent issue from an earlier plan-issues; closes with the milestone"
    still_open = sorted(b["number"] for b in blockers if b["state"] == "open")
    reasons = ["blocked by " + ", ".join(f"#{n}" for n in still_open)] if still_open else []
    waits = awaited(issue.get("body"))
    if waits:
        reasons.append(f"waits for {waits}")
    if reasons:
        return ", ".join(reasons)
    name = branch(issue["number"])
    if name in branches or pr:
        who = claimant(pr) or branches.get(name)
        return f"claimed by {who}" if who else f"branch {branch(issue['number'])} exists"
    return ""


def choose(
    issues: list[dict],
    blockers: dict[int, list[dict]],
    branches: dict[str, str | None],
    prs: dict[str, dict],
    who: str | None = None,
) -> tuple[dict | None, bool, list[tuple[dict, str]]]:
    """(pick, is_own_claim, skipped): this session's claim first, else the first ready issue."""
    ordered = sorted(issues, key=lambda i: (plan_number(i), i["number"]))
    if who:
        for issue in ordered:
            name = branch(issue["number"])
            if (claimant(prs.get(name)) or branches.get(name)) == who:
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


def github_remotes(checkout: Path) -> dict[str, str]:
    """Use only remotes whose fetch URL and every push URL agree on the repository."""
    targets: dict[str, set[str]] = {}
    for line in git(checkout, "remote", "-v").splitlines():
        name, address = line.split()[:2]
        match = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", address, re.I)
        targets.setdefault(name, set()).add(match[1].lower() if match else "")
    return {
        repo: name for name, repos in targets.items() if len(repos) == 1 for repo in repos if repo
    }


def github_remote(checkout: Path, repo: str) -> str:
    remote = github_remotes(checkout).get(repo.lower())
    if remote:
        return remote
    raise GhError(f"no remote of {checkout} points at github.com/{repo}")


def remote_branches(checkout: Path, remote: str) -> dict[str, str]:
    out = git(checkout, "ls-remote", "--heads", remote, "issue-*")
    tips = {}
    for line in out.splitlines():
        sha, ref = line.split()
        name = ref.removeprefix("refs/heads/")
        if claims.CLAIM_BRANCH.fullmatch(name):
            tips[name] = sha
    return tips


def open_issues(repo: str, milestone: str | None, number: int | None) -> list[dict]:
    if number is not None:
        issue = ih.rest(f"repos/{repo}/issues/{number}")
        return [issue] if issue["state"] == "open" and "pull_request" not in issue else []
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


def load(
    repo: str,
    milestone: str | None,
    number: int | None,
    checkout: Path,
    code_repo: str | None = None,
) -> tuple:
    code = code_repo or repo
    remote = github_remote(checkout, repo)
    if code != repo:
        github_remote(checkout, code)
    issues = open_issues(repo, milestone, number)
    blockers = {
        i["number"]: ih.rest_list(f"repos/{repo}/issues/{i['number']}/dependencies/blocked_by")
        for i in issues
        if PARENT_MARKER not in (i.get("body") or "")
    }
    heads = {branch(i["number"], repo if code != repo else ""): i["number"] for i in issues}
    prs = {}
    for pr in ih.rest_list(f"repos/{code}/pulls?state=open&per_page=100"):
        head = pr["head"]
        n = heads.get(head["ref"])
        if n and (head.get("repo") or {}).get("full_name", "").lower() == code.lower():
            if (repo.lower(), n) in check_pr.keyword_refs(pr["body"], code):
                prs[branch(n)] = pr
    candidates = {branch(n) for n in blockers} - prs.keys()
    tips = remote_branches(checkout, remote) if candidates else {}
    branches = claims.owners(repo, {name: tips[name] for name in tips.keys() & candidates}, {})
    return issues, blockers, branches, prs


def push_claim(checkout: Path, repo: str, number: int, who: str) -> bool:
    """Push issue-<N> with one empty claim commit; False when another session holds it."""
    base = ih.rest(f"repos/{repo}")["default_branch"]
    remote = github_remote(checkout, repo)
    git(checkout, "fetch", "-q", remote, base)
    tree = git(checkout, "rev-parse", "FETCH_HEAD^{tree}")
    parent = git(checkout, "rev-parse", "FETCH_HEAD")
    sha = git(checkout, "commit-tree", tree, "-p", parent, "-m", f"claim #{number} by {who}")
    ref = f"refs/heads/{branch(number)}"
    # A pre-push gate may review only what a local branch resolves to. The name is this claim's
    # own, because the checkout can already hold another issue-<N>.
    source = f"refs/heads/claim-{branch(number)}-{sha[:12]}"
    git(checkout, "update-ref", source, sha, "")
    try:
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(checkout),
                "push",
                "-q",
                f"--force-with-lease={ref}:",
                remote,
                f"{source}:{ref}",
            ],
            capture_output=True,
            text=True,
        )
    finally:
        git(checkout, "update-ref", "-d", source, sha)
    if proc.returncode == 0:
        return True
    if branch(number) in remote_branches(checkout, remote):
        return False
    raise GhError(f"git push {branch(number)}: {proc.stderr.strip()}")


def open_pr(repo: str, code: str, issue: dict, who: str) -> dict:
    """Compare the pushed trees, so empty commits and reverted changes cannot start CI."""
    n = issue["number"]
    base = ih.rest(f"repos/{code}")["default_branch"]
    source = repo if repo != code else ""
    head = branch(n, source)
    if not ih.rest(f"repos/{code}/compare/{base}...{head}")["files"]:
        raise GhError(f"{head} is unchanged from its base")
    fields = {
        "title": f"Implement {source}#{n}" if source else issue["title"],
        "head": head,
        "base": base,
        "body": f"Closes {source}#{n}.\n\n{CLAIM_MARKER}\nclaimed by {who}\n",
    }
    try:
        return ih.rest(f"repos/{code}/pulls", "POST", draft=True, **fields)
    except GhError as exc:
        if "draft" not in str(exc).lower():
            raise
        return ih.rest(f"repos/{code}/pulls", "POST", **fields)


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
            return pick, False, None, skipped
        branches = branches | {branch(pick["number"]): None}
        lost.add(pick["number"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    scope = ap.add_mutually_exclusive_group(required=True)
    scope.add_argument("--milestone")
    scope.add_argument("--issue", type=int, help="a single-issue plan's issue")
    ap.add_argument("--code-repo", help="repository for the implementation and PR")
    action = ap.add_mutually_exclusive_group()
    action.add_argument("--claim", action="store_true")
    action.add_argument("--open-pr", action="store_true")
    ap.add_argument("--who", help="machine and session id, recorded in the claim")
    ap.add_argument("--checkout", type=Path, default=Path.cwd(), help="git checkout of --repo")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if (args.claim or args.open_pr) and not args.who:
        ap.error("--claim and --open-pr need --who")
    if args.open_pr and not args.issue:
        ap.error("--open-pr needs --issue")
    code = args.code_repo or args.repo
    if code.lower() == args.repo.lower():
        code = args.repo
    try:
        data = load(args.repo, args.milestone, args.issue, args.checkout, code)
        if args.claim:
            pick, own, pr, skipped = claim_first(args.repo, args.checkout, args.who, data)
        else:
            pick, own, skipped = choose(*data, args.who)
            pr = data[3].get(branch(pick["number"])) if pick else None
            if args.open_pr:
                if not own or (pr and claimant(pr) != args.who):
                    raise GhError("this session does not hold the claim")
                pr = pr or open_pr(args.repo, code, pick, args.who)
    except GhError as exc:
        print(f"select_issue: {exc}", file=sys.stderr)
        return 2
    result = {
        "pick": pick and {"number": pick["number"], "title": pick["title"]},
        "branch": pick and branch(pick["number"], args.repo if code != args.repo else ""),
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
            print(f"next: #{pick['number']} {pick['title']} (branch {result['branch']}{how})")
        else:
            print("next: none - no ready open issue")
    return 0 if pick else 3


if __name__ == "__main__":
    sys.exit(main())
