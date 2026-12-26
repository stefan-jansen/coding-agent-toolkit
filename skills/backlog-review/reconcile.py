#!/usr/bin/env python3
"""Report lifecycle states of issues, PRs, branches and milestones that contradict each other.

    reconcile.py (--repo owner/name | --project owner/number) [--json] [--now ISO-TIME]

Each finding carries the number of its invariant:
  R2   a claim with no PR or a draft PR and no commit for over 24 hours
  R3   a merged PR whose closing issue is still open
  R4   an issue closed as completed that no merged PR closes
  R5   a closed parent issue with an open sub-issue
  R6   an open milestone past its due date with open issues, or with every issue closed
  R9   two or more open PRs that close the same issue
  R11  a branch `issue-<N>` whose issue is closed

"Closes" means GitHub's closing references (a closing keyword in a PR aimed at the default
branch, or a manual link), as `closingIssuesReferences` reports them. A Project covers the
repos its items live in, each read whole. Values are read at run time.

Read-only: every call is a GraphQL query. Exit 0 with the report, 2 on a gh or usage error.
Stdlib plus `gh`; reuses issue_hygiene.py beside it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "next-issue"))

import claims  # noqa: E402
import issue_hygiene as ih  # noqa: E402

INVARIANTS = {
    "R2": "claim with no push for 24 hours",
    "R3": "merged PR, closing issue still open",
    "R4": "closed as completed, no merged PR closes it",
    "R5": "closed parent, open sub-issue",
    "R6": "milestone past due with open issues, or every issue closed and still open",
    "R9": "two open PRs close the same issue",
    "R11": "branch issue-<N>, issue closed",
}
QUIET = timedelta(hours=24)

_PAGED = """
query %s($owner: String!, $name: String!, $first: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    %s(first: $first, after: $after%s) {
      pageInfo { hasNextPage endCursor }
      nodes { %s }
    }
  }
}
"""
QUERIES = {
    "issues": _PAGED
    % (
        "ReconcileIssues",
        "issues",
        ", orderBy: {field: CREATED_AT, direction: ASC}",
        """number title state stateReason
        closedByPullRequestsReferences(first: 20, includeClosedPrs: true) {
          nodes { number merged state isDraft headRefName repository { nameWithOwner }
            headRef { target { ... on Commit { committedDate } } } } }
        subIssues(first: 50) { nodes { number title state repository { nameWithOwner } } }""",
    ),
    "pullRequests": _PAGED
    % (
        "ReconcilePulls",
        "pullRequests",
        ", states: [OPEN, MERGED]",
        """number title state isDraft headRefName
        closingIssuesReferences(first: 50) {
          nodes { number title state repository { nameWithOwner } } }""",
    ),
    "refs": _PAGED
    % (
        "ReconcileBranches",
        "refs",
        ', refPrefix: "refs/heads/", query: "issue-"',
        "name target { ... on Commit { message committedDate } }",
    ),
    "milestones": _PAGED
    % (
        "ReconcileMilestones",
        "milestones",
        ", states: [OPEN]",
        """number title state dueOn
        open: issues(states: OPEN) { totalCount }
        closed: issues(states: CLOSED) { totalCount }""",
    ),
}

PROJECT_REPOS = """
query ReconcileProject($login: String!, $number: Int!, $first: Int!, $after: String) {
  %s(login: $login) {
    projectV2(number: $number) {
      items(first: $first, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes { content {
          ... on Issue { repository { nameWithOwner } }
          ... on PullRequest { repository { nameWithOwner } } } }
      }
    }
  }
}
"""


# --------------------------------------------------------------------------- reading


def read_repo(repo: str) -> dict:
    """Every node the detectors need, one paged query per connection."""
    owner, name = repo.split("/", 1)
    snap: dict = {"repo": repo}
    for conn, query in QUERIES.items():

        def page(after, conn=conn, query=query):
            data = ih.graphql(query, owner=owner, name=name, first=ih.PAGE_SIZE, after=after)
            return data["repository"][conn]

        snap[conn] = ih._pages(page)
    return snap


def project_repos(project: str) -> list[str]:
    login, number = project.split("/", 1)
    last_error = None
    for owner_kind in ("user", "organization"):

        def page(after, owner_kind=owner_kind):
            data = ih.graphql(
                PROJECT_REPOS % owner_kind,
                login=login,
                number=int(number),
                first=ih.PAGE_SIZE,
                after=after,
            )
            proj = (data.get(owner_kind) or {}).get("projectV2")
            if proj is None:
                raise ih.GhError(f"no project {project}")
            return proj["items"]

        try:
            items = ih._pages(page)
        except ih.GhError as exc:
            last_error = exc
            continue
        repos = {
            it["content"]["repository"]["nameWithOwner"]
            for it in items
            if (it.get("content") or {}).get("repository")
        }
        return sorted(repos)
    raise ih.GhError(f"project {project} not found as a user or organization project: {last_error}")


# --------------------------------------------------------------------------- detectors


def _ref(repo: str, node: dict, scope: str) -> str:
    other = node["repository"]["nameWithOwner"]
    return f"#{node['number']}" if other == scope else f"{other}#{node['number']}"


def _finding(rule: str, repo: str, subject: str, detail: str) -> dict:
    return {"rule": rule, "repo": repo, "subject": subject, "detail": detail}


def r2_quiet_claims(snap: dict, now: datetime) -> list[dict]:
    pulls = {p["headRefName"]: p for p in snap["pullRequests"] if p["state"] == "OPEN"}
    issues = {i["number"]: i for i in snap["issues"] if i["state"] == "OPEN"}
    out = []
    for ref in snap["refs"]:
        match = claims.CLAIM_BRANCH.fullmatch(ref["name"])
        if not match:
            continue
        n = int(match[1])
        target = ref.get("target") or {}
        owner = claims.commit_owner(n, target.get("message", ""))
        pr = pulls.get(ref["name"])
        if not pr and owner and n in issues:
            links = issues[n].get("closedByPullRequestsReferences", {}).get("nodes", [])
            pr = next(
                (
                    p
                    for p in links
                    if p.get("state") == "OPEN"
                    and p["headRefName"] == claims.branch(n, snap["repo"])
                ),
                None,
            )
            if pr:
                target = (pr.get("headRef") or {}).get("target") or {}
        if pr and pr["isDraft"]:
            detail = f"draft PR #{pr['number']}"
        elif not pr and owner and n in issues:
            detail = f"claimed by {owner}, no PR"
        else:
            continue
        committed = target.get("committedDate")
        if not committed:
            continue
        quiet = now - ih.parse_time(committed)
        if quiet > QUIET:
            out.append(
                _finding(
                    "R2",
                    snap["repo"],
                    f"branch {ref['name']}",
                    f"{detail}, last commit {committed[:16]}Z,"
                    f" {quiet.days}d {quiet.seconds // 3600}h ago",
                )
            )
    return out


def r3_merged_but_open(snap: dict, now: datetime) -> list[dict]:
    out = []
    for pr in snap["pullRequests"]:
        if pr["state"] != "MERGED":
            continue
        for issue in pr["closingIssuesReferences"]["nodes"]:
            if issue["state"] == "OPEN":
                out.append(
                    _finding(
                        "R3",
                        snap["repo"],
                        f"PR #{pr['number']}",
                        f"merged; closes {_ref(snap['repo'], issue, snap['repo'])}"
                        f" ({issue['title']}), which is open",
                    )
                )
    return out


def r4_completed_without_pr(snap: dict, now: datetime) -> list[dict]:
    out = []
    for issue in snap["issues"]:
        if issue["state"] != "CLOSED" or issue["stateReason"] != "COMPLETED":
            continue
        prs = issue["closedByPullRequestsReferences"]["nodes"]
        if not any(p["merged"] for p in prs):
            detail = "closed as completed; no merged PR closes it"
            if prs:
                refs = ", ".join(_ref(snap["repo"], p, snap["repo"]) for p in prs)
                detail += f" (unmerged: {refs})"
            out.append(_finding("R4", snap["repo"], f"issue #{issue['number']}", detail))
    return out


def r5_closed_parent_open_child(snap: dict, now: datetime) -> list[dict]:
    out = []
    for issue in snap["issues"]:
        if issue["state"] != "CLOSED":
            continue
        open_children = [c for c in issue["subIssues"]["nodes"] if c["state"] == "OPEN"]
        if open_children:
            refs = ", ".join(_ref(snap["repo"], c, snap["repo"]) for c in open_children)
            out.append(
                _finding(
                    "R5",
                    snap["repo"],
                    f"issue #{issue['number']}",
                    f"closed with open sub-issues {refs}",
                )
            )
    return out


def r6_milestones(snap: dict, now: datetime) -> list[dict]:
    out = []
    for m in snap["milestones"]:
        if m["state"] != "OPEN":
            continue
        n_open, n_closed = m["open"]["totalCount"], m["closed"]["totalCount"]
        subject = f"milestone '{m['title']}'"
        if n_open and ih.past_due(m["dueOn"], now):
            detail = f"due {m['dueOn'][:10]}, {n_open} open issues"
            out.append(_finding("R6", snap["repo"], subject, detail))
        elif not n_open and n_closed:
            detail = f"all {n_closed} issues closed, milestone open"
            out.append(_finding("R6", snap["repo"], subject, detail))
    return out


def r9_competing_prs(snap: dict, now: datetime) -> list[dict]:
    by_issue: dict[tuple[str, int], list[dict]] = {}
    titles: dict[tuple[str, int], dict] = {}
    for pr in snap["pullRequests"]:
        if pr["state"] != "OPEN":
            continue
        for issue in pr["closingIssuesReferences"]["nodes"]:
            k = (issue["repository"]["nameWithOwner"], issue["number"])
            by_issue.setdefault(k, []).append(pr)
            titles[k] = issue
    out = []
    for k, prs in sorted(by_issue.items()):
        if len(prs) > 1:
            numbers = ", ".join(f"#{p['number']}" for p in sorted(prs, key=lambda p: p["number"]))
            out.append(
                _finding(
                    "R9",
                    snap["repo"],
                    f"issue {_ref(snap['repo'], titles[k], snap['repo'])}",
                    f"open PRs {numbers} all close it",
                )
            )
    return out


def r11_branch_of_closed_issue(snap: dict, now: datetime) -> list[dict]:
    state = {i["number"]: i["state"] for i in snap["issues"]}
    out = []
    for ref in snap["refs"]:
        m = claims.CLAIM_BRANCH.match(ref["name"])
        if m and state.get(int(m.group(1))) == "CLOSED":
            out.append(
                _finding(
                    "R11",
                    snap["repo"],
                    f"branch {ref['name']}",
                    f"issue #{m.group(1)} is closed",
                )
            )
    return out


DETECTORS = (
    r2_quiet_claims,
    r3_merged_but_open,
    r4_completed_without_pr,
    r5_closed_parent_open_child,
    r6_milestones,
    r9_competing_prs,
    r11_branch_of_closed_issue,
)


def detect(snaps: list[dict], now: datetime) -> list[dict]:
    return [f for snap in snaps for d in DETECTORS for f in d(snap, now)]


# --------------------------------------------------------------------------- output


def counts(findings: list[dict]) -> dict[str, int]:
    return {rule: sum(f["rule"] == rule for f in findings) for rule in INVARIANTS}


def render_lines(findings: list[dict], heading: str = "##") -> list[str]:
    lines: list[str] = []
    for rule, what in INVARIANTS.items():
        group = [f for f in findings if f["rule"] == rule]
        lines += ["", f"{heading} {rule} {what} ({len(group)})", ""]
        lines += [f"- {f['repo']} {f['subject']}: {f['detail']}" for f in group] or ["None."]
    return lines


def load(repo: str | None, project: str | None) -> list[dict]:
    repos = [repo] if repo else project_repos(project)
    return [read_repo(r) for r in repos]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    scope = ap.add_mutually_exclusive_group(required=True)
    scope.add_argument("--repo", help="owner/name")
    scope.add_argument("--project", help="owner/number of a GitHub Project")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--now", help="judge as of this ISO time instead of the clock")
    args = ap.parse_args(argv)
    if args.project and not re.fullmatch(r"[^/\s]+/\d+", args.project):
        ap.error("--project takes owner/number, e.g. stefan-jansen/2")
    now = ih.parse_time(args.now) if args.now else datetime.now(timezone.utc)
    read_at = ih.now_utc()
    try:
        snaps = load(args.repo, args.project)
    except ih.GhError as exc:
        print(f"reconcile: {exc}", file=sys.stderr)
        return 2
    findings = detect(snaps, now)
    scope_name = args.repo or f"project {args.project}"
    if args.json:
        print(
            json.dumps(
                {
                    "scope": scope_name,
                    "repos": [s["repo"] for s in snaps],
                    "read_at": read_at,
                    "counts": counts(findings),
                    "findings": findings,
                },
                indent=2,
            )
        )
    else:
        head = [
            f"# Reconciliation: {scope_name}",
            "",
            f"Read {read_at}; repos {', '.join(s['repo'] for s in snaps)}; read-only.",
        ]
        print("\n".join(head + render_lines(findings)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
