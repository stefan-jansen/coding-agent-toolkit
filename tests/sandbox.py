"""Helpers for integration tests against the private sandbox repo and Project.

Everything a test creates carries a per-run token in its title and is deleted
at teardown, so runs do not see each other's issues.
"""

from __future__ import annotations

import json
import subprocess
import time
import uuid

import issue_hygiene as ih

REPO = "stefan-jansen/workflow-sandbox"
OWNER = "stefan-jansen"
PROJECT_TITLE = "Workflow sandbox"
ASSIGNEE = "stefan-jansen"


def token() -> str:
    return uuid.uuid4().hex[:6]


def gh_issue_create(title: str, body: str, *, assignee=None, labels=(), milestone=None) -> int:
    """File an issue the way a person does, through `gh issue create`."""
    args = ["gh", "issue", "create", "--repo", REPO, "--title", title, "--body", body]
    if assignee:
        args += ["--assignee", assignee]
    for label in labels:
        args += ["--label", label]
    if milestone:
        args += ["--milestone", milestone]
    url = subprocess.run(args, capture_output=True, text=True, check=True).stdout.strip()
    return int(url.rstrip("/").rsplit("/", 1)[1])


def issue(number: int) -> dict:
    return ih.rest(f"repos/{REPO}/issues/{number}")


def add_sub_issue(parent: int, child: int) -> None:
    ih.rest(f"repos/{REPO}/issues/{parent}/sub_issues", "POST", sub_issue_id=issue(child)["id"])


def ensure_label(name: str) -> None:
    names = {lb["name"].lower() for lb in ih.rest_list(f"repos/{REPO}/labels?per_page=100")}
    if name.lower() not in names:
        ih.rest(f"repos/{REPO}/labels", "POST", name=name, color="d93f0b")


def create_milestone(title: str, due: str | None) -> int:
    fields = {"title": title}
    if due:
        fields["due_on"] = f"{due}T12:00:00Z"
    return ih.rest(f"repos/{REPO}/milestones", "POST", **fields)["number"]


def delete_issue(number: int) -> None:
    node = issue(number)["node_id"]
    ih.graphql(
        "mutation($id: ID!) { deleteIssue(input: {issueId: $id}) { clientMutationId } }", id=node
    )


def delete_milestone(number: int) -> None:
    subprocess.run(
        ["gh", "api", "-X", "DELETE", f"repos/{REPO}/milestones/{number}"],
        capture_output=True,
        check=False,
    )


def milestones_titled(prefix: str) -> list[dict]:
    return [
        m
        for m in ih.rest_list(f"repos/{REPO}/milestones?state=all&per_page=100")
        if m["title"].startswith(prefix)
    ]


def project_number(title: str = PROJECT_TITLE) -> int | None:
    data = ih.graphql(
        "query($login: String!, $q: String!) { user(login: $login) {"
        " projectsV2(first: 50, query: $q) { nodes { number title } } } }",
        login=OWNER,
        q=title,
    )
    hits = [p["number"] for p in data["user"]["projectsV2"]["nodes"] if p["title"] == title]
    return hits[0] if hits else None


def add_to_project(number: int, issue_number: int) -> None:
    subprocess.run(
        [
            "gh",
            "project",
            "item-add",
            str(number),
            "--owner",
            OWNER,
            "--url",
            f"https://github.com/{REPO}/issues/{issue_number}",
        ],
        capture_output=True,
        check=True,
    )


def run_json(cmd: list[str]) -> tuple[int, dict]:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return proc.returncode, json.loads(proc.stdout) if proc.stdout.strip() else {}


def milestone_number(title: str) -> int | None:
    hits = [m["number"] for m in milestones_titled(title) if m["title"] == title]
    return hits[0] if hits else None


def milestone_issues(title: str) -> list[dict]:
    number = milestone_number(title)
    if number is None:
        return []
    return [issue(i["number"]) for i in ih.milestone_issues(REPO, number)]


def issues_mentioning(text: str) -> list[int]:
    """Open issues whose body names `text`, wherever they sit: an issue left
    outside its milestone by a failed run still names the milestone in its
    plan reference. GraphQL, since the REST list lags new issues."""
    owner, name = REPO.split("/")
    data = ih.graphql(
        """query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
          issues(states: OPEN, last: 100) { nodes { number body } } } }""",
        owner=owner,
        name=name,
    )
    nodes = data["repository"]["issues"]["nodes"]
    return [i["number"] for i in nodes if text in i["body"]]


def blocked_by(number: int) -> list[int]:
    path = f"repos/{REPO}/issues/{number}/dependencies/blocked_by?per_page=100"
    return sorted(i["number"] for i in ih.rest_list(path))


def sub_issue_links(issues: list[dict]) -> int:
    return sum(
        len(ih.rest_list(f"repos/{REPO}/issues/{i['number']}/sub_issues?per_page=100"))
        for i in issues
    )


def priority_labels() -> list[str]:
    return [
        lb["name"]
        for lb in ih.rest_list(f"repos/{REPO}/labels?per_page=100")
        if lb["name"].lower().startswith("priority:")
    ]


def projects_titled(title: str = PROJECT_TITLE) -> int:
    data = ih.graphql(
        "query($login: String!, $q: String!) { user(login: $login) {"
        " projectsV2(first: 50, query: $q) { nodes { title } } } }",
        login=OWNER,
        q=title,
    )
    return sum(p["title"] == title for p in data["user"]["projectsV2"]["nodes"])


def project_items(number: int) -> dict[int, dict]:
    """Issue number -> {target, status} for the sandbox repo's issues on the Project."""
    query = (
        "query($login: String!, $n: Int!, $first: Int!, $after: String) { user(login: $login) {"
        " projectV2(number: $n) { items(first: $first, after: $after) {"
        " pageInfo { hasNextPage endCursor } nodes {"
        " content { ... on Issue { number repository { nameWithOwner } } }"
        ' t: fieldValueByName(name: "Target date") { ... on ProjectV2ItemFieldDateValue { date } }'
        ' s: fieldValueByName(name: "Status") {'
        " ... on ProjectV2ItemFieldSingleSelectValue { name } } } } } } }"
    )

    def page(after):
        data = ih.graphql(query, login=OWNER, n=number, first=100, after=after)
        return data["user"]["projectV2"]["items"]

    out = {}
    for it in ih._pages(page):
        c = it.get("content") or {}
        if c.get("repository", {}).get("nameWithOwner") == REPO:
            out[c["number"]] = {
                "target": (it.get("t") or {}).get("date"),
                "status": (it.get("s") or {}).get("name"),
            }
    return out


BOT_WORKFLOW = ".github/workflows/bot-comment.yml"
BOT_WORKFLOW_TEXT = """\
name: bot-comment
on:
  workflow_dispatch:
    inputs:
      issue:
        description: issue number to comment on
        required: true
permissions:
  issues: write
jobs:
  comment:
    runs-on: [self-hosted, workflow-sandbox]
    steps:
      - env:
          GH_TOKEN: ${{ github.token }}
          ISSUE: ${{ inputs.issue }}
        run: gh issue comment "$ISSUE" --repo "$GITHUB_REPOSITORY" --body "Automated reminder."
"""


def bot_comment(number: int, timeout: float = 300) -> str:
    """Have github-actions[bot] comment on an issue; return the comment's created_at."""
    import base64
    import time

    try:
        ih.rest(f"repos/{REPO}/contents/{BOT_WORKFLOW}")
    except ih.GhError:
        ih.rest(
            f"repos/{REPO}/contents/{BOT_WORKFLOW}",
            "PUT",
            message="test: workflow that comments as a bot",
            content=base64.b64encode(BOT_WORKFLOW_TEXT.encode()).decode(),
        )
    deadline = time.monotonic() + timeout
    while True:  # a just-added workflow is not dispatchable for a few seconds
        proc = subprocess.run(
            [
                "gh",
                "api",
                "-X",
                "POST",
                f"repos/{REPO}/actions/workflows/bot-comment.yml/dispatches",
                "-f",
                "ref=main",
                "-f",
                f"inputs[issue]={number}",
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            break
        if time.monotonic() > deadline:
            raise ih.GhError(proc.stderr)
        time.sleep(5)
    while time.monotonic() < deadline:
        bots = [
            c
            for c in ih.rest_list(f"repos/{REPO}/issues/{number}/comments")
            if c["user"]["type"] == "Bot"
        ]
        if bots:
            return bots[-1]["created_at"]
        time.sleep(5)
    raise TimeoutError(f"no bot comment on #{number} after {timeout}s")


def _post(path: str, body: dict) -> dict:
    return json.loads(ih.gh("api", "-X", "POST", path, "--input", "-", stdin=json.dumps(body)))


def branch_with_commit(branch: str, path: str, committed_at: str | None = None) -> str:
    """Branch `branch` off main with one commit adding `path`; `committed_at` (ISO) sets the
    commit's author and committer dates, which the contents API ignores. Returns the sha."""
    main = ih.rest(f"repos/{REPO}/git/ref/heads/main")["object"]["sha"]
    base_tree = ih.rest(f"repos/{REPO}/git/commits/{main}")["tree"]["sha"]
    tree = _post(
        f"repos/{REPO}/git/trees",
        {
            "base_tree": base_tree,
            "tree": [{"path": path, "mode": "100644", "type": "blob", "content": path + "\n"}],
        },
    )["sha"]
    commit: dict = {"message": f"test: {path}", "tree": tree, "parents": [main]}
    if committed_at:
        who = {"name": "sandbox", "email": "sandbox@example.invalid", "date": committed_at}
        commit |= {"author": who, "committer": who}
    sha = _post(f"repos/{REPO}/git/commits", commit)["sha"]
    _post(f"repos/{REPO}/git/refs", {"ref": f"refs/heads/{branch}", "sha": sha})
    return sha


def open_pr(branch: str, title: str, body: str, draft: bool = False) -> int:
    return ih.rest(
        f"repos/{REPO}/pulls", "POST", title=title, head=branch, base="main", body=body, draft=draft
    )["number"]


def merge_pr(number: int) -> None:
    """GitHub refuses a merge for some seconds after another one changed the base branch."""
    for wait in (2, 4, 8, 16, None):
        try:
            ih.rest(f"repos/{REPO}/pulls/{number}/merge", "PUT", merge_method="squash")
            return
        except ih.GhError as error:
            if "Base branch was modified" not in str(error) or wait is None:
                raise
            time.sleep(wait)


def close_pr(number: int) -> None:
    subprocess.run(
        ["gh", "api", "-X", "PATCH", f"repos/{REPO}/pulls/{number}", "-f", "state=closed"],
        capture_output=True,
        check=False,
    )


def close_issue(number: int, reason: str) -> None:
    ih.rest(f"repos/{REPO}/issues/{number}", "PATCH", state="closed", state_reason=reason)


def reopen_issue(number: int) -> None:
    ih.rest(f"repos/{REPO}/issues/{number}", "PATCH", state="open")


def delete_branch(branch: str) -> None:
    subprocess.run(
        ["gh", "api", "-X", "DELETE", f"repos/{REPO}/git/refs/heads/{branch}"],
        capture_output=True,
        check=False,
    )
