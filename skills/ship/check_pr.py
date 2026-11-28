#!/usr/bin/env python3
"""The ship gate: refuse a PR whose evidence or closing references are incomplete.

    check_pr.py --repo owner/name --pr N [--json]

Refuses, naming each missing item, when the PR body lacks a non-empty
Reuse, Performance or Tests section, when the PR has no milestone, or when an
open issue in the PR's milestone is not in its closing references. A section
counts under a heading of any level, a bold line, or a <details><summary>
block. Closing references are the union of GitHub's closingIssuesReferences and
the `close/fix/resolve #N` keywords in the PR body and commit messages.

Exit status: 0 the PR may merge, 1 refused, 2 gh or usage error.
Stdlib plus `gh`; reuses ../backlog-review/issue_hygiene.py.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backlog-review"))

import issue_hygiene as ih  # noqa: E402

SECTIONS = ("Reuse", "Performance", "Tests")
KEYWORD = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+([\w.-]+/[\w.-]+)?#(\d+)\b", re.I
)

PR_QUERY = """
query($owner: String!, $name: String!, $pr: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $pr) {
      number title body state
      milestone { number title }
      commits(first: 250) { nodes { commit { message } } }
      closingIssuesReferences(first: 100) {
        nodes { number repository { nameWithOwner } }
      }
    }
  }
}
"""


def keyword_refs(text: str, repo: str) -> set[int]:
    """Issue numbers in `repo` that a closing keyword in `text` names."""
    return {
        int(num)
        for other, num in KEYWORD.findall(text or "")
        if not other or other.lower() == repo.lower()
    }


def closing_refs(pr: dict, repo: str) -> set[int]:
    refs = keyword_refs(pr["body"], repo)
    for node in pr["commits"]["nodes"]:
        refs |= keyword_refs(node["commit"]["message"], repo)
    for node in pr["closingIssuesReferences"]["nodes"]:
        if node["repository"]["nameWithOwner"].lower() == repo.lower():
            refs.add(node["number"])
    return refs


def missing_sections(body: str) -> list[str]:
    return [name for name in SECTIONS if not ih.has_content(ih.section(body, name))]


def gate(pr: dict, open_issues: list[dict], repo: str) -> list[str]:
    """One message per reason the PR must not merge."""
    problems = [
        f"PR body has no non-empty '{name}' section" for name in missing_sections(pr["body"])
    ]
    if not pr["milestone"]:
        problems.append("PR has no milestone, so its issues cannot be checked")
        return problems
    refs = closing_refs(pr, repo)
    for issue in sorted(open_issues, key=lambda i: i["number"]):
        if issue["number"] not in refs:
            problems.append(
                f"open issue #{issue['number']} in milestone '{pr['milestone']['title']}'"
                f" is not in the PR's closing references ({issue['title']})"
            )
    return problems


def fetch(repo: str, number: int) -> tuple[dict, list[dict]]:
    owner, name = repo.split("/", 1)
    data = ih.graphql(PR_QUERY, owner=owner, name=name, pr=number)
    pr = data["repository"]["pullRequest"]
    if pr is None:
        raise ih.GhError(f"{repo} has no PR #{number}")
    issues = []
    if pr["milestone"]:
        issues = [
            i for i in ih.milestone_issues(repo, pr["milestone"]["number"]) if i["state"] == "open"
        ]
    return pr, issues


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pr", required=True, type=int)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        pr, issues = fetch(args.repo, args.pr)
    except ih.GhError as exc:
        print(f"check_pr: {exc}", file=sys.stderr)
        return 2
    problems = gate(pr, issues, args.repo)
    if args.json:
        print(
            json.dumps(
                {
                    "repo": args.repo,
                    "pr": args.pr,
                    "milestone": (pr["milestone"] or {}).get("title"),
                    "open_issues": [i["number"] for i in issues],
                    "problems": problems,
                },
                indent=2,
            )
        )
    else:
        verdict = "REFUSE" if problems else "OK"
        print(f"check_pr: {verdict} {args.repo}#{args.pr} {pr['title']}")
        for p in problems:
            print(f"  {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
