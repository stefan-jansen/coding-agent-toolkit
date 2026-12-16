#!/usr/bin/env python3
"""Close a milestone once none of its issues is open.

    close_milestone.py --repo owner/name --milestone N

Run by ship after each merge. While an open issue in the milestone is not a
parent (its body lacks the plan-issues parent marker), it prints those issues
and changes nothing. Otherwise it closes the milestone. plan-issues creates no
parent; a milestone it made before 1.11.0 has one, which is closed as completed
first. Safe to run again: a closed milestone is reported and left.

Exit status: 0 done or nothing to do, 2 gh or usage error.
Stdlib plus `gh`, REST only; reuses ../backlog-review/issue_hygiene.py.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backlog-review"))

import issue_hygiene as ih  # noqa: E402


def parents_to_close(open_issues: list[dict]) -> list[int] | None:
    """The open legacy parents to close, or None while another issue is still open."""
    parents = [i["number"] for i in open_issues if ih.PARENT_MARKER in (i.get("body") or "")]
    return None if len(parents) < len(open_issues) else sorted(parents)


def open_issues(repo: str, milestone: int) -> list[dict]:
    """Open issues in the milestone. The list endpoint lags by seconds behind an issue a
    merge just closed, so each issue it lists is read again on its own."""
    items = ih.rest_list(f"repos/{repo}/issues?milestone={milestone}&state=open&per_page=100")
    issues = [i for i in items if "pull_request" not in i]
    return [
        i
        for i in issues
        if ih.PARENT_MARKER in (i.get("body") or "")
        or ih.rest(f"repos/{repo}/issues/{i['number']}")["state"] == "open"
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--milestone", required=True, type=int, help="milestone number")
    args = ap.parse_args(argv)
    try:
        milestone = ih.rest(f"repos/{args.repo}/milestones/{args.milestone}")
        if milestone["state"] == "closed":
            print(f"milestone '{milestone['title']}' already closed")
            return 0
        issues = open_issues(args.repo, args.milestone)
        parents = parents_to_close(issues)
        if parents is None:
            left = ", ".join(f"#{i['number']}" for i in issues)
            print(f"milestone '{milestone['title']}' stays open: {left}")
            return 0
        for n in parents:
            ih.rest(
                f"repos/{args.repo}/issues/{n}", "PATCH", state="closed", state_reason="completed"
            )
        ih.rest(f"repos/{args.repo}/milestones/{args.milestone}", "PATCH", state="closed")
    except ih.GhError as exc:
        print(f"close_milestone: {exc}", file=sys.stderr)
        return 2
    closed = "".join(f", parent #{n}" for n in parents)
    print(f"closed milestone '{milestone['title']}'{closed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
