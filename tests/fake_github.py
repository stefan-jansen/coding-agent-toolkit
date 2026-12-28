"""An in-memory GitHub: the REST and GraphQL calls of materialize.py and update_issues.py.

Install with `FakeGitHub().install(monkeypatch)`; the object then holds every
label, milestone, issue, link and Project item the run wrote, for the test to
read back.
"""

from __future__ import annotations

import re

import issue_hygiene as ih
import materialize

REPO = "o/r"


class FakeGitHub:
    def __init__(self) -> None:
        self.labels: list[str] = []
        self.milestones: list[dict] = []
        self.issues: dict[int, dict] = {}
        self.blocked_by: dict[int, set[int]] = {}
        self.sub_issue_links: list[tuple[int, int]] = []
        self.projects: list[dict] = []
        self.branches: list[str] = []
        self.comments: list[tuple[int, str]] = []
        self.writes: list[tuple[str, str]] = []  # method and path of every REST call but GET
        self.next_number = 1

    # -- state helpers for tests

    def add_milestone(self, title: str, due: str | None = None, description: str = "") -> int:
        number = len(self.milestones) + 1
        due_on = f"{due}T12:00:00Z" if due else None
        self.milestones.append(
            {
                "number": number,
                "title": title,
                "state": "open",
                "due_on": due_on,
                "description": description,
            }
        )
        return number

    def add_issue(self, title: str, body: str, milestone: int | None = None, **extra) -> dict:
        number = self.next_number
        self.next_number += 1
        issue = {
            "number": number,
            "id": 1000 + number,
            "node_id": f"I_{number}",
            "title": title,
            "body": body,
            "state": "open",
            "milestone": milestone,
            "labels": extra.get("labels", []),
            "assignees": extra.get("assignees", []),
        }
        self.issues[number] = issue
        return issue

    def milestone(self, title: str) -> dict:
        return next(m for m in self.milestones if m["title"] == title)

    def in_milestone(self, number: int) -> list[dict]:
        return [i for i in self.issues.values() if i["milestone"] == number]

    def items(self) -> dict[int, dict]:
        """Issue number -> {target, status} on the one Project."""
        by_node = {i["node_id"]: n for n, i in self.issues.items()}
        (proj,) = self.projects
        return {by_node[c]: dict(v) for c, v in proj["items"].items()}

    # -- REST

    def rest(self, path: str, method: str = "GET", **fields):
        path = path.removeprefix(f"repos/{REPO}")
        if method != "GET":
            self.writes.append((method, path))
        if method == "GET" and path == "":
            return {"node_id": "R_1"}
        if method == "POST" and path == "/labels":
            self.labels.append(fields["name"])
            return {"name": fields["name"]}
        if method == "POST" and path == "/milestones":
            self.add_milestone(fields["title"], None, fields.get("description", ""))
            self.milestones[-1]["due_on"] = fields.get("due_on")
            return self.milestones[-1]
        if m := re.fullmatch(r"/milestones/(\d+)", path):
            ms = self.milestones[int(m.group(1)) - 1]
            ms.update(fields)
            return ms
        if method == "POST" and path == "/issues":
            return self.add_issue(
                fields["title"],
                fields["body"],
                fields.get("milestone"),
                labels=fields.get("labels", []),
                assignees=fields.get("assignees", []),
            )
        if m := re.fullmatch(r"/issues/(\d+)/comments", path):
            self.comments.append((int(m.group(1)), fields["body"]))
            return {}
        if m := re.fullmatch(r"/issues/(\d+)/dependencies/blocked_by/(\d+)", path):
            assert method == "DELETE"
            self.blocked_by[int(m.group(1))].remove(int(m.group(2)) - 1000)
            return None
        if m := re.fullmatch(r"/issues/(\d+)/dependencies/blocked_by", path):
            blocker = next(i for i in self.issues.values() if i["id"] == fields["issue_id"])
            self.blocked_by.setdefault(int(m.group(1)), set()).add(blocker["number"])
            return {}
        if m := re.fullmatch(r"/issues/(\d+)/sub_issues", path):
            child = next(i for i in self.issues.values() if i["id"] == fields["sub_issue_id"])
            self.sub_issue_links.append((int(m.group(1)), child["number"]))
            return {}
        if method == "PATCH" and (m := re.fullmatch(r"/issues/(\d+)", path)):
            self.issues[int(m.group(1))].update(fields)
            return self.issues[int(m.group(1))]
        raise AssertionError(f"unexpected REST call {method} {path} {fields}")

    def rest_list(self, path: str) -> list:
        path = path.removeprefix(f"repos/{REPO}").split("?", 1)[0]
        if path == "/labels":
            return [{"name": n} for n in self.labels]
        if path == "/milestones":
            return [dict(m) for m in self.milestones]
        if m := re.fullmatch(r"/issues/(\d+)/dependencies/blocked_by", path):
            blockers = sorted(self.blocked_by.get(int(m.group(1)), ()))
            return [{"number": n, "id": 1000 + n} for n in blockers]
        if m := re.fullmatch(r"/issues/(\d+)/labels", path):
            return [{"name": n} for n in self.issues[int(m.group(1))]["labels"]]
        if path == "/git/matching-refs/heads/issue-":
            return [{"ref": f"refs/heads/{b}"} for b in self.branches if b.startswith("issue-")]
        if m := re.fullmatch(r"/issues/(\d+)/sub_issues", path):
            parent = int(m.group(1))
            return [{"number": c} for p, c in self.sub_issue_links if p == parent]
        raise AssertionError(f"unexpected REST list {path}")

    def milestone_issues(self, repo: str, number: int) -> list[dict]:
        return [dict(i) for i in self.in_milestone(number)]

    # -- GraphQL (Projects)

    def graphql(self, query: str, **v):
        if "projectsV2(first: 100, query:" in query:
            if "organization(" in query:
                return {"organization": None}
            nodes = [{k: p[k] for k in ("id", "number", "title", "closed")} for p in self.projects]
            return {"user": {"id": "U_1", "projectsV2": {"nodes": nodes}}}
        if "createProjectV2(" in query:
            proj = {
                "id": f"P_{len(self.projects) + 1}",
                "number": len(self.projects) + 1,
                "title": v["title"],
                "closed": False,
                "fields": {
                    "Status": {
                        "id": "F_status",
                        "name": "Status",
                        "options": [{"id": "O_todo", "name": "Todo"}],
                    }
                },
                "items": {},
            }
            self.projects.append(proj)
            return {"createProjectV2": {"projectV2": proj}}
        proj = next((p for p in self.projects if p["id"] in (v.get("id"), v.get("p"))), None)
        if "createProjectV2Field(" in query:
            proj["fields"][v["n"]] = {"id": "F_target", "name": v["n"]}
            return {}
        if "fields(first: 100)" in query:
            return {"node": {"fields": {"nodes": list(proj["fields"].values())}}}
        if "items(first:" in query:
            nodes = [
                {
                    "id": f"PI_{c}",
                    "content": {"id": c},
                    "target": {"date": f["target"]} if f.get("target") else None,
                    "status": {"name": f["status"]} if f.get("status") else None,
                }
                for c, f in proj["items"].items()
            ]
            return {"node": {"items": {"pageInfo": {"hasNextPage": False}, "nodes": nodes}}}
        if "addProjectV2ItemById(" in query:
            proj["items"][v["c"]] = {}
            return {"addProjectV2ItemById": {"item": {"id": f"PI_{v['c']}"}}}
        if "updateProjectV2ItemFieldValue(" in query:
            item = proj["items"][v["i"].removeprefix("PI_")]
            if m := re.search(r'date: "([^"]+)"', query):
                item["target"] = m.group(1)
            if 'singleSelectOptionId: "O_todo"' in query:
                item["status"] = "Todo"
            return {}
        raise AssertionError(f"unexpected GraphQL {query[:80]}")

    def install(self, monkeypatch) -> FakeGitHub:
        for name in ("rest", "rest_list", "graphql"):
            monkeypatch.setattr(materialize, name, getattr(self, name))
        monkeypatch.setattr(ih, "milestone_issues", self.milestone_issues)
        monkeypatch.setattr(ih, "all_issues", lambda repo: [dict(i) for i in self.issues.values()])
        monkeypatch.setattr(ih, "load", lambda repo, project, milestone=None: [])
        monkeypatch.setattr(materialize, "token_scopes", lambda: {"project", "repo"})
        return self
