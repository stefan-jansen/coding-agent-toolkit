#!/usr/bin/env python3
"""Pick the next issue of a milestone, and optionally claim it.

    select_issue.py --repo <owner/name> [--milestone <title>] [--range <base>..<branch>]
                    [--claim --who <text>] [--stale-hours 2] [--json]

The next issue is the first open sub-issue in plan order (the `Issue N` of its
Plan reference footer) that is not yet committed on the milestone branch, has
no blocker still open, and is not claimed by another session. An issue counts
as shipped when `git log <range>` holds its `Closes #N` footer, and a blocker
shipped on the branch counts as resolved, since every issue of a milestone
merges in one PR.

Claimed means Project Status "In progress" with a claim comment newer than
`--stale-hours`. An older claim, or one whose comment names `--who`, does not
block: the first is abandoned, the second is this session's own.

`--claim` sets the issue's Project Status to In progress and comments
`claimed by <who>`. Exit 0 with a pick, 3 when nothing is selectable (each
open issue is listed with the reason), 2 on a usage or `gh` error.

Stdlib plus `gh`. Reuses ../backlog-review/issue_hygiene.py by relative path.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backlog-review"))

import issue_hygiene as ih  # noqa: E402
from issue_hygiene import GhError, graphql  # noqa: E402

PARENT_MARKER = "<!-- plan-issues:parent -->"
CLAIM_MARKER = "<!-- next-issue:claim -->"
PLAN_NUMBER = re.compile(r"\*\*Plan reference\*\*: .* - Issue (\d+) in milestone")
CLOSES = re.compile(r"^Closes #(\d+)\.?\s*$", re.MULTILINE | re.IGNORECASE)
IN_PROGRESS = "in progress"

QUERY = """
query($owner: String!, $name: String!, $number: Int!, $first: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    milestone(number: $number) {
      issues(states: OPEN, first: $first, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id number title body
          blockedBy(first: 50) { nodes { number state } }
          comments(last: 30) { nodes { body createdAt } }
          projectItems(first: 10) { nodes {
            id
            project { id title field(name: "Status") {
              ... on ProjectV2SingleSelectField { id options { id name } } } }
            fieldValueByName(name: "Status") {
              ... on ProjectV2ItemFieldSingleSelectValue { name } }
          } }
        }
      }
    }
  }
}
"""


def plan_number(issue: dict) -> int:
    m = PLAN_NUMBER.search(issue.get("body") or "")
    return int(m.group(1)) if m else issue["number"]


def last_claim(issue: dict) -> dict | None:
    claims = [c for c in issue["comments"]["nodes"] if CLAIM_MARKER in (c.get("body") or "")]
    return max(claims, key=lambda c: c["createdAt"]) if claims else None


def status(issue: dict) -> str | None:
    for item in issue["projectItems"]["nodes"]:
        value = item.get("fieldValueByName") or {}
        if value.get("name"):
            return value["name"]
    return None


def skip_reason(
    issue: dict, shipped: set[int], now: datetime, who: str | None, stale: timedelta
) -> str | None:
    """Why `issue` cannot be picked now, or None when it can."""
    if PARENT_MARKER in (issue.get("body") or ""):
        return "parent issue; closes with the PR"
    if issue["number"] in shipped:
        return "already committed on the branch"
    open_blockers = [
        b["number"]
        for b in issue["blockedBy"]["nodes"]
        if b["state"] == "OPEN" and b["number"] not in shipped
    ]
    if open_blockers:
        return "blocked by " + ", ".join(f"#{n}" for n in sorted(open_blockers))
    if (status(issue) or "").lower() == IN_PROGRESS:
        claim = last_claim(issue)
        if claim is None:
            return "In progress with no claim comment"
        if who and f"claimed by {who}" in claim["body"]:
            return None
        claimed_at = datetime.fromisoformat(claim["createdAt"].replace("Z", "+00:00"))
        if now - claimed_at < stale:
            return "claimed: " + claim["body"].replace(CLAIM_MARKER, "").strip()
    return None


def choose(
    issues: list[dict],
    shipped: set[int],
    now: datetime,
    who: str | None = None,
    stale: timedelta = timedelta(hours=2),
) -> tuple[dict | None, list[tuple[dict, str]]]:
    """The first selectable issue in plan order, and the reason each earlier one was skipped."""
    skipped = []
    for issue in sorted(issues, key=lambda i: (plan_number(i), i["number"])):
        reason = skip_reason(issue, shipped, now, who, stale)
        if reason is None:
            return issue, skipped
        skipped.append((issue, reason))
    return None, skipped


def shipped_numbers(rev_range: str | None) -> set[int]:
    if not rev_range:
        return set()
    out = subprocess.run(
        ["git", "log", "--format=%B", rev_range], capture_output=True, text=True, check=True
    ).stdout
    return {int(n) for n in CLOSES.findall(out)}


def milestone_number(repo: str, title: str | None) -> tuple[int, str]:
    open_ms = ih.rest_list(f"repos/{repo}/milestones?state=open&per_page=100")
    if title is not None:
        hit = next((m for m in open_ms if m["title"] == title), None)
        if hit is None:
            raise SystemExit(f"select_issue: no open milestone titled '{title}' in {repo}")
        return hit["number"], hit["title"]
    if len(open_ms) != 1:
        names = "\n  ".join(f"{m['title']} ({m['open_issues']} open)" for m in open_ms)
        raise SystemExit(
            f"select_issue: {len(open_ms)} open milestones in {repo}; pass --milestone:\n  {names}"
        )
    return open_ms[0]["number"], open_ms[0]["title"]


def load(repo: str, number: int) -> list[dict]:
    owner, name = repo.split("/", 1)

    def page(after):
        data = graphql(QUERY, owner=owner, name=name, number=number, first=50, after=after)
        return data["repository"]["milestone"]["issues"]

    return ih._pages(page)


def claim(repo: str, issue: dict, who: str) -> list[str]:
    """Set Status to In progress on every Project holding the issue; comment the claim."""
    done = []
    for item in issue["projectItems"]["nodes"]:
        field = item["project"].get("field") or {}
        option = next(
            (o["id"] for o in field.get("options", []) if o["name"].lower() == IN_PROGRESS), None
        )
        if not option:
            continue
        graphql(
            "mutation($p: ID!, $i: ID!, $f: ID!, $o: String!) { updateProjectV2ItemFieldValue("
            "input: {projectId: $p, itemId: $i, fieldId: $f, value: {singleSelectOptionId: $o}})"
            " { projectV2Item { id } } }",
            p=item["project"]["id"],
            i=item["id"],
            f=field["id"],
            o=option,
        )
        done.append(item["project"]["title"])
    ih.rest(
        f"repos/{repo}/issues/{issue['number']}/comments",
        "POST",
        body=f"{CLAIM_MARKER}\nclaimed by {who}",
    )
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--milestone")
    ap.add_argument("--range", dest="rev_range", help="<base>..<branch> for shipped issues")
    ap.add_argument("--claim", action="store_true")
    ap.add_argument("--who", help="machine and session id, written in the claim comment")
    ap.add_argument("--stale-hours", type=float, default=2.0)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.claim and not args.who:
        ap.error("--claim needs --who")
    try:
        number, title = milestone_number(args.repo, args.milestone)
        issues = load(args.repo, number)
        shipped = shipped_numbers(args.rev_range)
        now = datetime.now(timezone.utc)
        pick, skipped = choose(issues, shipped, now, args.who, timedelta(hours=args.stale_hours))
        projects = claim(args.repo, pick, args.who) if pick and args.claim else []
    except (GhError, subprocess.CalledProcessError) as exc:
        print(f"select_issue: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(
            json.dumps(
                {
                    "milestone": title,
                    "pick": pick and {"number": pick["number"], "title": pick["title"]},
                    "claimed_on": projects,
                    "skipped": [{"number": i["number"], "reason": r} for i, r in skipped],
                }
            )
        )
    else:
        for issue, reason in skipped:
            print(f"  skip #{issue['number']} {issue['title']}: {reason}")
        if pick:
            note = f" (claimed; In progress on {', '.join(projects)})" if args.claim else ""
            print(f"next: #{pick['number']} {pick['title']}{note}")
        else:
            print(f"next: none - no selectable open issue in '{title}'")
    return 0 if pick else 3


if __name__ == "__main__":
    sys.exit(main())
