"""The issue repository owns the claim. The code repository owns the PR."""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backlog-review"))

import issue_hygiene as ih  # noqa: E402

CLAIM_BRANCH = re.compile(r"^issue-(\d+)$")


def branch(number: int, source: str = "") -> str:
    return f"issue-{number}" + (f"-from-{source.lower()}" if source else "")


def commit_message(repo: str, sha: str) -> str:
    return ih.rest(f"repos/{repo}/git/commits/{sha}")["message"]


def commit_owner(number: int, message: str) -> str | None:
    match = re.fullmatch(rf"claim #{number} by (.+)", message.partition("\n")[0])
    return match[1].strip() if match else None


def owners(repo: str, tips: dict[str, str], messages: dict[str, str]) -> dict[str, str | None]:
    """Share immutable messages across remotes. Comparisons depend on the repository base."""
    result = {}
    base = None
    first = {}
    for name, sha in tips.items():
        n = int(name.removeprefix("issue-"))
        if sha not in messages:
            messages[sha] = commit_message(repo, sha)
        who = commit_owner(n, messages[sha])
        if not who:
            if sha not in first:
                base = base or ih.rest(f"repos/{repo}")["default_branch"]
                commits = ih.rest(f"repos/{repo}/compare/{base}...{sha}?per_page=1")["commits"]
                first[sha] = commits[0]["commit"]["message"] if commits else ""
            who = commit_owner(n, first[sha])
        result[name] = who
    return result
