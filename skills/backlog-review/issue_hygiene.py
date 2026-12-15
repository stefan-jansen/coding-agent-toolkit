#!/usr/bin/env python3
"""Report each open issue that lacks a field the issue contract requires.

    issue_hygiene.py --repo <owner/name> [--milestone <title>] [--json]
    issue_hygiene.py --project <owner/number> [--json]

Required per open issue: an assignee; exactly one `priority:p0`-`p2` label; a
non-empty `Acceptance criteria` section; a due date on its milestone, if it has
one. An issue of a multi-issue plan (body marker `<!-- plan-issues -->`) also
needs a milestone; it needs no parent issue. A one-PR issue needs no milestone.

Exits 1 when any violation exists, 0 when none, 2 on a usage or `gh` error.
Stdlib plus the `gh` CLI. `plan-issues`, `ship` and `backlog-review` run this
file by relative path and import its helpers.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone

PLAN_MARKER = "<!-- plan-issues -->"
# The parent issue plan-issues created before milestones went onto the Project alone;
# next-issue skips it and ship closes it with its milestone.
PARENT_MARKER = "<!-- plan-issues:parent -->"
PRIORITY = re.compile(r"^priority:p[0-2]$", re.IGNORECASE)
FIELDS = (
    "assignee",
    "priority",
    "milestone",
    "milestone-due-date",
    "acceptance-criteria",
)
PAGE_SIZE = 100


class GhError(RuntimeError):
    pass


def gh(*args: str, stdin: str | None = None) -> str:
    """Run `gh` and return stdout; raise GhError with stderr on failure."""
    proc = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise GhError(f"gh {' '.join(args[:3])} ...: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout


def graphql(query: str, **variables: object) -> dict:
    """Run a GraphQL query; ints go as typed fields, everything else as strings."""
    args = ["api", "graphql", "-f", f"query={query}"]
    for key, value in variables.items():
        if value is None:
            continue
        flag = "-F" if isinstance(value, int) else "-f"
        args += [flag, f"{key}={value}"]
    return json.loads(gh(*args))["data"]


def rest(path: str, method: str = "GET", **fields: object) -> object:
    """One REST call. Typed fields (-F) for ints/bools, raw (-f) for strings."""
    args = ["api", "-X", method, path]
    for key, value in fields.items():
        if isinstance(value, list):
            for item in value:
                args += ["-f", f"{key}[]={item}"]
        elif isinstance(value, (bool, int)):
            args += ["-F", f"{key}={json.dumps(value)}"]
        else:
            args += ["-f", f"{key}={value}"]
    out = gh(*args)
    return json.loads(out) if out.strip() else None


def rest_list(path: str) -> list:
    """Every element of a paginated REST list endpoint."""
    out = gh("api", "--paginate", path, "--jq", ".[]")
    return [json.loads(line) for line in out.splitlines() if line.strip()]


ISSUE_FIELDS = """
fragment IssueFields on Issue {
  id number title body url state updatedAt createdAt
  repository { nameWithOwner }
  assignees(first: 20) { nodes { login } }
  labels(first: 50) { nodes { name } }
  milestone { number title dueOn state }
  parent { number repository { nameWithOwner } }
  lastEditedAt editor { __typename login }
  timelineItems(last: 30) {
    nodes {
      __typename
      ... on IssueComment { createdAt author { __typename login } }
      ... on LabeledEvent { createdAt actor { __typename login } }
      ... on UnlabeledEvent { createdAt actor { __typename login } }
      ... on AssignedEvent { createdAt actor { __typename login } }
      ... on UnassignedEvent { createdAt actor { __typename login } }
      ... on MilestonedEvent { createdAt actor { __typename login } }
      ... on DemilestonedEvent { createdAt actor { __typename login } }
      ... on RenamedTitleEvent { createdAt actor { __typename login } }
      ... on ReopenedEvent { createdAt actor { __typename login } }
      ... on CrossReferencedEvent { createdAt actor { __typename login } }
      ... on ReferencedEvent { createdAt actor { __typename login } }
      ... on SubIssueAddedEvent { createdAt actor { __typename login } }
      ... on SubIssueRemovedEvent { createdAt actor { __typename login } }
      ... on ParentIssueAddedEvent { createdAt actor { __typename login } }
      ... on ParentIssueRemovedEvent { createdAt actor { __typename login } }
    }
  }
}
"""

REPO_QUERY = (
    """
query($owner: String!, $name: String!, $first: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    issues(states: OPEN, first: $first, after: $after,
           orderBy: {field: CREATED_AT, direction: ASC}) {
      pageInfo { hasNextPage endCursor }
      nodes { ...IssueFields }
    }
  }
}
"""
    + ISSUE_FIELDS
)

PROJECT_QUERY = """
query($login: String!, $number: Int!, $first: Int!, $after: String) {
  %s(login: $login) {
    projectV2(number: $number) {
      title
      items(first: $first, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes { content { __typename ... on Issue { ...IssueFields } } }
      }
    }
  }
}
"""


def _pages(fetch_page) -> list[dict]:
    nodes: list[dict] = []
    after = None
    while True:
        conn = fetch_page(after)
        nodes.extend(conn["nodes"])
        if not conn["pageInfo"]["hasNextPage"]:
            return nodes
        after = conn["pageInfo"]["endCursor"]


def fetch_repo_issues(repo: str) -> list[dict]:
    owner, name = repo.split("/", 1)

    def page(after):
        data = graphql(REPO_QUERY, owner=owner, name=name, first=PAGE_SIZE, after=after)
        return data["repository"]["issues"]

    return _pages(page)


MILESTONE_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $first: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    milestone(number: $number) {
      issues(states: [OPEN, CLOSED], first: $first, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes { id databaseId number title body state }
      }
    }
  }
}
"""


def milestone_issues(repo: str, number: int) -> list[dict]:
    """Every issue in a milestone, open or closed, read through GraphQL.

    The REST list endpoint lags a just-created issue by seconds, which made a
    quick re-run of plan-issues miss it; the GraphQL connection does not.
    Keys follow REST: `id` is the database id, `node_id` the GraphQL id.
    """
    owner, name = repo.split("/", 1)

    def page(after):
        data = graphql(
            MILESTONE_QUERY, owner=owner, name=name, number=number, first=PAGE_SIZE, after=after
        )
        milestone = data["repository"]["milestone"]
        if milestone is None:
            raise GhError(f"{repo} has no milestone #{number}")
        return milestone["issues"]

    return _rest_keys(_pages(page))


ALL_ISSUES_QUERY = """
query($owner: String!, $name: String!, $first: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    issues(states: [OPEN, CLOSED], first: $first, after: $after) {
      pageInfo { hasNextPage endCursor }
      nodes { id databaseId number title body state }
    }
  }
}
"""


def all_issues(repo: str) -> list[dict]:
    """Every issue in the repo, open or closed, through GraphQL; keys as milestone_issues."""
    owner, name = repo.split("/", 1)

    def page(after):
        data = graphql(ALL_ISSUES_QUERY, owner=owner, name=name, first=PAGE_SIZE, after=after)
        return data["repository"]["issues"]

    return _rest_keys(_pages(page))


def _rest_keys(nodes: list[dict]) -> list[dict]:
    return [
        {
            "number": n["number"],
            "title": n["title"],
            "body": n["body"],
            "state": n["state"].lower(),
            "id": n["databaseId"],
            "node_id": n["id"],
        }
        for n in nodes
    ]


def fetch_project_issues(project: str) -> list[dict]:
    """Open issues on a user's or organization's Project; other item types are skipped."""
    login, number = project.split("/", 1)
    last_error = None
    for owner_kind in ("user", "organization"):
        query = PROJECT_QUERY % owner_kind + ISSUE_FIELDS

        def page(after, query=query, owner_kind=owner_kind):
            data = graphql(query, login=login, number=int(number), first=PAGE_SIZE, after=after)
            proj = (data.get(owner_kind) or {}).get("projectV2")
            if proj is None:
                raise GhError(f"no project {project}")
            return proj["items"]

        try:
            items = _pages(page)
        except GhError as exc:
            last_error = exc
            continue
        contents = [it["content"] for it in items if it.get("content")]
        return [c for c in contents if c.get("__typename") == "Issue" and c["state"] == "OPEN"]
    raise GhError(f"project {project} not found as a user or organization project: {last_error}")


# A section starts at a Markdown heading of any level, a bold-only line, or a
# <summary> of a collapsed <details> block, so the name is found wherever an
# author put it.
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_BOLD = re.compile(r"^\s*\*\*(.+?)\*\*\s*$")
_SUMMARY = re.compile(r"<summary>\s*(?:<b>|<strong>)?(.*?)(?:</b>|</strong>)?\s*</summary>", re.I)
_DETAILS_END = re.compile(r"</details>", re.I)
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def _name_matches(text: str, name: str) -> bool:
    return re.sub(r"[\s:*_`]+$", "", text.strip()).strip().lower() == name.lower()


def section(body: str | None, name: str) -> str | None:
    """Text of the section called `name`, or None when no such heading exists."""
    lines = (body or "").splitlines()
    for i, line in enumerate(lines):
        heading, bold, summary = _HEADING.match(line), _BOLD.match(line), _SUMMARY.search(line)
        if heading and _name_matches(heading.group(2), name):
            level = len(heading.group(1))

            def stop(lx, level=level):
                h = _HEADING.match(lx)
                return (h and len(h.group(1)) <= level) or _DETAILS_END.search(lx)

        elif bold and _name_matches(bold.group(1), name):

            def stop(lx):
                return _HEADING.match(lx) or _BOLD.match(lx) or _DETAILS_END.search(lx)

        elif summary and _name_matches(summary.group(1), name):

            def stop(lx):
                return _DETAILS_END.search(lx)

        else:
            continue
        out = []
        for following in lines[i + 1 :]:
            if stop(following):
                break
            out.append(following)
        return "\n".join(out)
    return None


def has_content(text: str | None) -> bool:
    return bool(text) and bool(_COMMENT.sub("", text).strip())


def violations(issue: dict) -> list[dict]:
    """The missing required fields of one open issue."""
    found: list[tuple[str, str]] = []
    if not issue["assignees"]["nodes"]:
        found.append(("assignee", "no assignee"))
    prios = [lb["name"] for lb in issue["labels"]["nodes"] if PRIORITY.match(lb["name"])]
    if len(prios) != 1:
        found.append(
            ("priority", "no priority:p0-p2 label" if not prios else "labels " + ", ".join(prios))
        )
    milestone = issue.get("milestone")
    planned = PLAN_MARKER in (issue.get("body") or "")
    if not milestone:
        if planned:
            found.append(("milestone", "plan issue without a milestone"))
    elif not milestone.get("dueOn"):
        found.append(("milestone-due-date", f"milestone '{milestone['title']}' has no due date"))
    if not has_content(section(issue.get("body"), "Acceptance criteria")):
        found.append(("acceptance-criteria", "no non-empty 'Acceptance criteria' section"))
    repo = issue["repository"]["nameWithOwner"]
    return [
        {
            "repo": repo,
            "number": issue["number"],
            "field": field,
            "detail": detail,
            "title": issue["title"],
            "url": issue.get("url", ""),
        }
        for field, detail in found
    ]


def check(issues: list[dict]) -> list[dict]:
    return [v for issue in issues for v in violations(issue)]


def load(repo: str | None, project: str | None, milestone: str | None = None) -> list[dict]:
    issues = fetch_repo_issues(repo) if repo else fetch_project_issues(project)
    if milestone is not None:
        issues = [i for i in issues if (i.get("milestone") or {}).get("title") == milestone]
    return issues


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def past_due(due: str | None, now: datetime) -> bool:
    """A milestone is due through the whole of its due day; GitHub stores a time with it."""
    return bool(due) and parse_time(due).date() < now.date()


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def render(scope: str, checked_at: str, issues: list[dict], found: list[dict]) -> str:
    lines = [f"issue_hygiene: {scope}, read {checked_at}, {len(issues)} open issues"]
    if not found:
        lines.append("  0 violations")
    for v in found:
        lines.append(f"  {v['repo']}#{v['number']}  {v['field']:<20} {v['detail']}  ({v['title']})")
    if found:
        lines.append(f"  {len(found)} violations")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    scope = ap.add_mutually_exclusive_group(required=True)
    scope.add_argument("--repo", help="owner/name")
    scope.add_argument("--project", help="owner/number of a GitHub Project")
    ap.add_argument("--milestone", help="only issues in this milestone (title)")
    ap.add_argument("--json", action="store_true", help="print JSON")
    args = ap.parse_args(argv)
    if args.project and not re.fullmatch(r"[^/\s]+/\d+", args.project):
        ap.error("--project takes owner/number, e.g. stefan-jansen/2")

    checked_at = now_utc()
    try:
        issues = load(args.repo, args.project, args.milestone)
    except GhError as exc:
        print(f"issue_hygiene: {exc}", file=sys.stderr)
        return 2
    found = check(issues)
    scope_name = args.repo or f"project {args.project}"
    if args.milestone:
        scope_name += f", milestone '{args.milestone}'"
    if args.json:
        payload = {
            "scope": scope_name,
            "checked_at": checked_at,
            "issues_checked": len(issues),
            "violations": found,
        }
        print(json.dumps(payload, indent=2))
    else:
        print(render(scope_name, checked_at, issues, found))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
