#!/usr/bin/env python3
"""Stop hook: refuse to end a Claude turn while this session holds unblocked claimed work.

Search open PRs across repositories and inspect claim branches on the checkout's
GitHub remotes. Before the PR exists the issue carries any Blocked: line. A GitHub
failure must never trap a session. Pending tasks and wakeups resume it themselves.

Stdlib plus `gh`; reuses select_issue.py beside this file.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import claims  # noqa: E402
import issue_hygiene as ih  # noqa: E402
import select_issue  # noqa: E402
from check_pr import keyword_refs  # noqa: E402

BLOCKED = re.compile(r"^Blocked: *\S", re.MULTILINE)


def claimed_prs(session_id: str) -> list[dict]:
    """Open PRs whose claim names this Claude session."""
    out = ih.gh(
        "search",
        "prs",
        f'"{session_id}"',
        "--state",
        "open",
        "--limit",
        "100",
        "--json",
        "number,url,body",
    )
    prs = json.loads(out or "[]")
    return [
        pr for pr in prs if (select_issue.claimant(pr) or "").split()[-2:] == ["claude", session_id]
    ]


def claimed_issues(checkout: Path, session_id: str, prs: list[dict]) -> list[dict]:
    """A PR supersedes the issue as the place to record a blocker."""
    linked: dict[str, set[str]] = {}
    for pr in prs:
        repo = "/".join(pr["url"].split("/")[3:5])
        for home, n in keyword_refs(pr["body"], repo):
            linked.setdefault(home, set()).add(claims.branch(n))
    issues = []
    messages: dict[str, str] = {}
    for repo, remote in select_issue.github_remotes(checkout).items():
        try:
            tips = select_issue.remote_branches(checkout, remote)
            for name in linked.get(repo, ()):
                tips.pop(name, None)
            for name, who in claims.owners(repo, tips, messages).items():
                if (who or "").split()[-2:] != ["claude", session_id]:
                    continue
                n = int(name.removeprefix("issue-"))
                issue = ih.rest(f"repos/{repo}/issues/{n}")
                if issue["state"] == "open":
                    issues.append(
                        {"url": f"https://github.com/{repo}/issues/{n}", "body": issue["body"]}
                    )
        except ih.GhError as exc:
            print(f"claim_stop_guard: {repo} not checked: {exc}", file=sys.stderr)
    return issues


def reason(prs: list[dict]) -> str:
    urls = "\n".join(f"- {pr['url']}" for pr in prs)
    return (
        "This session holds claimed work with no recorded blocker:\n"
        f"{urls}\n"
        "Continue the work now. If it cannot go on without a person or an event this"
        " session cannot cause (a stop condition of the skill), add one line"
        " `Blocked: <what is needed, from whom>` to the listed issue or PR body, say the same"
        " in your reply, and end the turn. Remove the line when the work resumes."
    )


def decide(event: dict) -> dict | None:
    """The hook's answer: a block, or None to let the turn end."""
    session_id = event.get("session_id")
    if not session_id or event.get("background_tasks") or event.get("session_crons"):
        return None
    work = claimed_prs(session_id)
    if event.get("cwd"):
        try:
            work.extend(claimed_issues(Path(event["cwd"]), session_id, work))
        except ih.GhError as exc:
            print(f"claim_stop_guard: branches not checked: {exc}", file=sys.stderr)
    open_work = [item for item in work if not BLOCKED.search(item["body"] or "")]
    if not open_work:
        return None
    return {"decision": "block", "reason": reason(open_work)}


def main() -> int:
    try:
        answer = decide(json.load(sys.stdin))
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"claim_stop_guard: not checked: {exc}", file=sys.stderr)
        return 0
    if answer:
        print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main())
