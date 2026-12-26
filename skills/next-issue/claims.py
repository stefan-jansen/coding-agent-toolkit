"""The issue repository owns the claim. The code repository owns the PR."""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backlog-review"))

import issue_hygiene as ih  # noqa: E402

CLAIM_BRANCH = re.compile(r"^issue-(\d+)$")
REFS = """
query ReconcileBranches($owner: String!, $name: String!, $first: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    refs(first: $first, after: $after, refPrefix: "refs/heads/", query: "issue-") {
      pageInfo { hasNextPage endCursor }
      nodes { name target { ... on Commit { oid message committedDate } }
              associatedPullRequests(first: 1, states: OPEN) { totalCount } }
    }
  }
}
"""


def branch(number: int, source: str = "") -> str:
    return f"issue-{number}" + (f"-from-{source.lower()}" if source else "")


def refs(repo: str) -> list[dict]:
    owner, name = repo.split("/", 1)

    def page(after):
        data = ih.graphql(REFS, owner=owner, name=name, first=ih.PAGE_SIZE, after=after)
        return data["repository"]["refs"]

    return ih._pages(page)


def commit_owner(number: int, message: str) -> str | None:
    match = re.fullmatch(rf"claim #{number} by (.+)", message.partition("\n")[0])
    return match[1].strip() if match else None


def owners(repo: str, numbers: set[int] | None = None) -> dict[str, str | None]:
    """Keep unknown branches occupied and recover a claim after a push interrupted PR creation."""
    result = {}
    base = None
    for ref in refs(repo):
        match = CLAIM_BRANCH.fullmatch(ref["name"])
        if not match or (numbers is not None and int(match[1]) not in numbers):
            continue
        n = int(match[1])
        tip = ref["target"]
        who = commit_owner(n, tip["message"])
        if not who and not ref["associatedPullRequests"]["totalCount"]:
            base = base or ih.rest(f"repos/{repo}")["default_branch"]
            comparison = ih.rest(f"repos/{repo}/compare/{base}...{tip['oid']}?per_page=1")
            if comparison["commits"]:
                who = commit_owner(n, comparison["commits"][0]["commit"]["message"])
        result[ref["name"]] = who
    return result
