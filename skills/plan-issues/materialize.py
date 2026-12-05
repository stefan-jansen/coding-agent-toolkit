#!/usr/bin/env python3
"""Project a plan.md onto GitHub: milestone, parent issue, sub-issues, labels, Project.

    materialize.py --repo <owner/name> --plan <plan.md> [--spec <spec.md>]
                   [--milestone <title>] [--apply]

Without --apply it prints what it would do and touches nothing. With --apply it
creates or reuses, in order: the `priority:` labels, the milestone with its due
date, one parent issue, one sub-issue per plan issue, the sub-issue links, the
"blocked by" links from each `Blocked by:` line, and the Project with its Status
and Target date fields and one item per issue. Once every sub-issue exists, it
rewrites plan references (`Issue 2`, `Issues 2-4`, `Issues 2 and 3`) in their
bodies to GitHub numbers, leaving the `Plan reference` footer, code spans and
quoted text as written.
Every step matches existing objects (labels case-insensitively, issues by title
or the parent marker, items by content) before creating anything, so a re-run
creates nothing. It ends with the issue_hygiene.py report for the milestone.

Stdlib plus `gh`. Reuses ../decompose/check_plan.py and
../backlog-review/issue_hygiene.py by relative path.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "decompose"))
sys.path.insert(0, str(HERE.parent / "backlog-review"))

import check_plan  # noqa: E402
import issue_hygiene as ih  # noqa: E402
from issue_hygiene import GhError, graphql, rest, rest_list  # noqa: E402

PARENT_MARKER = "<!-- plan-issues:parent -->"
SINGLE_MARKER = "<!-- plan-issues:single -->"  # a one-issue plan: no milestone, no parent
LABEL_COLORS = {"p0": "b60205", "p1": "d93f0b", "p2": "fbca04"}
TARGET_DATE = "Target date"


def plan_title(lines: list[str], fallback: str) -> str:
    for ln in lines:
        if m := re.match(r"^#\s+Plan:\s*(.+?)\s*$", ln):
            return m.group(1)
    return fallback


def objective(spec: Path | None, lines: list[str]) -> str:
    """The spec's Objective section, else the plan's opening paragraphs."""
    if spec and spec.is_file():
        text = ih.section(spec.read_text(), "Objective")
        if ih.has_content(text):
            return text.strip()
    out = []
    for ln in lines[1:]:
        if ln.startswith("#") or any(rx.match(ln) for rx in check_plan.PLAN_FIELDS.values()):
            break
        out.append(ln)
    return "\n".join(out).strip() or "(no objective stated in the plan)"


def load_plan(plan_path: Path, spec: Path | None, milestone: str | None) -> dict:
    lines = plan_path.read_text().splitlines()
    errors = check_plan.check(lines)
    if errors:
        raise SystemExit("materialize: plan fails check_plan.py:\n  " + "\n  ".join(errors))
    parsed = check_plan.parse(lines)
    fields = parsed["fields"]
    title = milestone or (parsed["milestones"][0][1] if parsed["milestones"] else None)
    prios = sorted(i["priority"].lower() for i in parsed["issues"] if i["priority"])
    return {
        "path": plan_path,
        "warnings": check_plan.contract_warnings(lines),
        "milestone": title,
        "due": fields.get("Due"),
        "assignee": fields.get("Assignee"),
        "project": fields.get("Project"),
        "title": plan_title(lines, title),
        "objective": objective(spec, lines),
        "spec": spec,
        "parent_priority": prios[0] if prios else None,
        "issues": parsed["issues"],
    }


def parent_body(plan: dict) -> str:
    spec = f"Spec: `{plan['spec']}`\n\n" if plan["spec"] else ""
    prio = f"Priority: {plan['parent_priority']}\n\n" if plan["parent_priority"] else ""
    return (
        f"{PARENT_MARKER}\n{prio}### Objective\n\n{plan['objective']}\n\n{spec}"
        "### Acceptance criteria\n\n"
        "- Every sub-issue of this issue is closed by the milestone's PR.\n"
        "- The acceptance criteria the sub-issues state hold on the merged result.\n\n"
        f"---\n\n**Plan reference**: `{plan['path']}` - parent of milestone `{plan['milestone']}`."
    )


def sub_body(plan: dict, issue: dict) -> str:
    body = "\n".join(issue["body"])
    return (
        f"{ih.PLAN_MARKER}\n{body}\n\n---\n\n**Plan reference**: `{plan['path']}` - "
        f"Issue {issue['number']} in milestone `{plan['milestone']}`."
    )


FOOTER = "\n---\n\n**Plan reference**"
# "Issue 2", "issues 2-4", "Issues 2, 3 and 5": the word, then numbers joined by
# commas, "and", or a range dash.
REF = re.compile(r"\b([Ii]ssues?)\s+(\d+(?:\s*(?:,|\band\b|-|–|\bto\b)\s*\d+)*)\b")
REF_SEP = re.compile(r"\s*(,|\band\b|-|–|\bto\b)\s*")
LITERAL = re.compile(r"(`[^`\n]*`|\"[^\"\n]*\")")  # code spans and quoted text stay as written


def _ref(match: re.Match, numbers: dict[int, int]) -> str:
    word, spec = match.group(1), match.group(2)
    parts = REF_SEP.split(spec)  # number, separator, number, ...
    plan_nums: list[int] = [int(parts[0])]
    for sep, num in zip(parts[1::2], parts[2::2]):
        n = int(num)
        if sep in ("-", "–", "to") and n > plan_nums[-1]:
            plan_nums += list(range(plan_nums[-1] + 1, n + 1))
        else:
            plan_nums.append(n)
    if not all(n in numbers for n in plan_nums):
        return match.group(0)
    refs = [f"#{numbers[n]}" for n in plan_nums]
    joined = refs[0] if len(refs) == 1 else ", ".join(refs[:-1]) + " and " + refs[-1]
    return f"{word} {joined}"


def rewrite_refs(body: str, numbers: dict[int, int]) -> str:
    """Plan issue numbers in `body` replaced by GitHub numbers, footer untouched."""
    cut = body.find(FOOTER)
    head, footer = (body, "") if cut < 0 else (body[:cut], body[cut:])
    pieces = LITERAL.split(head)
    for i in range(0, len(pieces), 2):  # even pieces lie outside code spans and quotes
        pieces[i] = REF.sub(lambda m: _ref(m, numbers), pieces[i])
    return "".join(pieces) + footer


def single_body(plan: dict, issue: dict) -> str:
    body = "\n".join(issue["body"])
    return (
        f"{SINGLE_MARKER}\n{body}\n\n---\n\n**Plan reference**: `{plan['path']}` - one-issue plan."
    )


def labels_for(priority: str | None) -> list[str]:
    return [f"priority:{priority.lower()}"] if priority else []


# --------------------------------------------------------------------------- dry run


def dry_run(plan: dict, repo: str) -> None:
    who = plan["assignee"] or "none (no Assignee: line)"
    print("plan-issues - DRY RUN")
    print(f"  plan:      {plan['path']}")
    print(f"  repo:      {repo}")
    if plan["milestone"] is None:
        print("  milestone: none (one-issue plan: one issue, no milestone, no parent)")
    else:
        print(f"  milestone: {plan['milestone']}  due {plan['due'] or 'none (no Due: line)'}")
    print(f"  assignee:  {who}")
    print(
        f"  project:   {plan['project'] or 'none (no Project: line)'}"
        + (f" (fields Status, {TARGET_DATE})" if plan["project"] else "")
    )
    prio = plan["parent_priority"] or "none"
    if plan["milestone"] is not None:
        print(f"  parent:    {plan['title']}  priority {prio}")
    for issue in plan["issues"]:
        labels = ", ".join(labels_for(issue["priority"])) or "no priority label"
        print(
            f"    sub-issue {issue['number']} - {issue['title']}  ({labels}; "
            f"{len(issue['body'])} body lines)"
        )
    edges = [(b, i["number"]) for i in plan["issues"] for b in i["blocked_by"]]
    if edges:
        print(f"  blocked-by links: {len(edges)}")
        for b, n in edges:
            print(f"    issue {n} blocked by issue {b}")
    refs = sum(len(REF.findall(LITERAL.sub("", "\n".join(i["body"])))) for i in plan["issues"])
    print(f"  plan references to rewrite to GitHub numbers once the issues exist: {refs}")
    for w in plan["warnings"]:
        print(f"  warning: {w}")
    print("\nRe-run with --apply to create. Existing objects are matched and reused.")


# --------------------------------------------------------------------------- apply


def token_scopes() -> set[str] | None:
    """The gh token's OAuth scopes; None when the token reports none (fine-grained, app)."""
    for line in ih.gh("api", "--include", "user").splitlines()[1:]:
        if not line.strip():
            break
        name, _, value = line.partition(":")
        if name.strip().lower() == "x-oauth-scopes":
            return {s.strip() for s in value.split(",") if s.strip()}
    return None


class Applier:
    def __init__(self, repo: str, plan: dict):
        self.repo, self.plan = repo, plan
        self.owner = repo.split("/", 1)[0]
        self.created: dict[str, int] = {}

    def log(self, kind: str, created: bool, text: str) -> None:
        if created:
            self.created[kind] = self.created.get(kind, 0) + 1
        print(f"  {'created' if created else 'found  '} {kind}: {text}")

    def ensure_labels(self) -> None:
        wanted = {lb for i in self.plan["issues"] for lb in labels_for(i["priority"])}
        if not wanted:
            return
        existing = {
            lb["name"].lower() for lb in rest_list(f"repos/{self.repo}/labels?per_page=100")
        }
        for name in sorted(wanted):
            if name.lower() in existing:
                self.log("label", False, name)
                continue
            rest(
                f"repos/{self.repo}/labels",
                "POST",
                name=name,
                color=LABEL_COLORS[name.split(":")[1]],
            )
            self.log("label", True, name)

    def ensure_milestone(self) -> int:
        title, due = self.plan["milestone"], self.plan["due"]
        found = [
            m
            for m in rest_list(f"repos/{self.repo}/milestones?state=all&per_page=100")
            if m["title"] == title
        ]
        if found:
            ms = found[0]
            if ms["state"] != "open":
                raise GhError(f"milestone '{title}' exists and is closed; reopen or rename it")
            self.log("milestone", False, f"#{ms['number']} {title}")
            have = (ms.get("due_on") or "")[:10]
            if due and not have:
                rest(
                    f"repos/{self.repo}/milestones/{ms['number']}",
                    "PATCH",
                    due_on=f"{due}T12:00:00Z",
                )
                print(f"  set     milestone due date: {due}")
            elif due and have != due:
                print(f"  note    milestone due date {have} differs from plan {due}; left as is")
            return ms["number"]
        fields = {"title": title}
        if due:
            fields["due_on"] = f"{due}T12:00:00Z"
        ms = rest(f"repos/{self.repo}/milestones", "POST", **fields)
        self.log("milestone", True, f"#{ms['number']} {title} due {due or 'none'}")
        return ms["number"]

    def milestone_issues(self, number: int) -> list[dict]:
        return ih.milestone_issues(self.repo, number)

    def create_issue(self, title: str, body: str, labels: list[str], milestone: int | None) -> dict:
        fields: dict = {"title": title, "body": body}
        if milestone is not None:
            fields["milestone"] = milestone
        if labels:
            fields["labels"] = labels
        if self.plan["assignee"]:
            fields["assignees"] = [self.plan["assignee"]]
        return rest(f"repos/{self.repo}/issues", "POST", **fields)

    def ensure_issues(self, milestone: int) -> tuple[dict, list[dict]]:
        existing = self.milestone_issues(milestone)
        parent = next((i for i in existing if PARENT_MARKER in (i.get("body") or "")), None)
        if parent:
            self.log("parent issue", False, f"#{parent['number']} {parent['title']}")
        else:
            parent = self.create_issue(
                self.plan["title"],
                parent_body(self.plan),
                labels_for(self.plan["parent_priority"]),
                milestone,
            )
            self.log("parent issue", True, f"#{parent['number']} {parent['title']}")
        by_title = {i["title"]: i for i in existing if i["number"] != parent["number"]}
        subs = []
        for issue in self.plan["issues"]:
            hit = by_title.get(issue["title"])
            if hit:
                self.log("sub-issue", False, f"#{hit['number']} {hit['title']}")
                subs.append(hit)
                continue
            new = self.create_issue(
                issue["title"], sub_body(self.plan, issue), labels_for(issue["priority"]), milestone
            )
            self.log("sub-issue", True, f"#{new['number']} {new['title']}")
            subs.append(new)
        return parent, subs

    def ensure_links(self, parent: dict, subs: list[dict]) -> None:
        linked = {
            i["number"]
            for i in rest_list(
                f"repos/{self.repo}/issues/{parent['number']}/sub_issues?per_page=100"
            )
        }
        for sub in subs:
            if sub["number"] in linked:
                self.log("sub-issue link", False, f"#{sub['number']} under #{parent['number']}")
                continue
            rest(
                f"repos/{self.repo}/issues/{parent['number']}/sub_issues",
                "POST",
                sub_issue_id=sub["id"],
            )
            self.log("sub-issue link", True, f"#{sub['number']} under #{parent['number']}")

    def ensure_refs(self, subs: list[dict]) -> None:
        """Rewrite plan issue numbers to GitHub numbers; edit only bodies that change."""
        numbers = {i["number"]: s["number"] for i, s in zip(self.plan["issues"], subs)}
        print("  number map: " + ", ".join(f"Issue {p} -> #{g}" for p, g in numbers.items()))
        for sub in subs:
            body = sub.get("body") or ""
            new = rewrite_refs(body, numbers)
            if new == body:
                self.log("reference rewrite", False, f"#{sub['number']} (no change)")
                continue
            rest(f"repos/{self.repo}/issues/{sub['number']}", "PATCH", body=new)
            sub["body"] = new
            self.log("reference rewrite", True, f"#{sub['number']}")

    def ensure_blocked_by(self, subs: list[dict]) -> None:
        by_plan = {i["number"]: s for i, s in zip(self.plan["issues"], subs)}
        for issue, sub in zip(self.plan["issues"], subs):
            if not issue["blocked_by"]:
                continue
            path = f"repos/{self.repo}/issues/{sub['number']}/dependencies/blocked_by"
            have = {i["number"] for i in rest_list(f"{path}?per_page=100")}
            for b in issue["blocked_by"]:
                blocker = by_plan[b]
                text = f"#{sub['number']} blocked by #{blocker['number']}"
                if blocker["number"] in have:
                    self.log("blocked-by link", False, text)
                    continue
                rest(path, "POST", issue_id=blocker["id"])
                self.log("blocked-by link", True, text)

    # -- Project

    def find_project(self, title: str) -> dict | None:
        for kind in ("user", "organization"):
            try:
                data = graphql(
                    "query($login: String!, $q: String!) { %s(login: $login) { id"
                    " projectsV2(first: 100, query: $q) { nodes { id number title closed } } } }"
                    % kind,
                    login=self.owner,
                    q=title,
                )
            except GhError:
                continue
            owner = data.get(kind)
            if not owner:
                continue
            hits = [p for p in owner["projectsV2"]["nodes"] if p["title"] == title]
            hits.sort(key=lambda p: p["closed"])
            return {"owner_id": owner["id"], "project": hits[0] if hits else None}
        raise GhError(f"cannot resolve '{self.owner}' as a user or organization")

    def ensure_project(self, title: str) -> dict:
        found = self.find_project(title)
        if found["project"]:
            proj = found["project"]
            self.log("project", False, f"#{proj['number']} {title}")
            return proj
        repo_id = rest(f"repos/{self.repo}")["node_id"]
        data = graphql(
            "mutation($owner: ID!, $title: String!, $repo: ID!) { createProjectV2(input:"
            " {ownerId: $owner, title: $title, repositoryId: $repo})"
            " { projectV2 { id number title } } }",
            owner=found["owner_id"],
            title=title,
            repo=repo_id,
        )
        proj = data["createProjectV2"]["projectV2"]
        self.log("project", True, f"#{proj['number']} {title}")
        return proj

    def project_fields(self, project_id: str) -> dict[str, dict]:
        data = graphql(
            "query($id: ID!) { node(id: $id) { ... on ProjectV2 { fields(first: 100) { nodes {"
            " ... on ProjectV2FieldCommon { id name dataType }"
            " ... on ProjectV2SingleSelectField { options { id name } } } } } } }",
            id=project_id,
        )
        return {f["name"]: f for f in data["node"]["fields"]["nodes"] if f}

    def ensure_target_date_field(self, project_id: str) -> dict:
        fields = self.project_fields(project_id)
        if TARGET_DATE in fields:
            self.log("project field", False, TARGET_DATE)
            return fields
        graphql(
            "mutation($p: ID!, $n: String!) { createProjectV2Field(input:"
            " {projectId: $p, dataType: DATE, name: $n}) { projectV2Field {"
            " ... on ProjectV2Field { id } } } }",
            p=project_id,
            n=TARGET_DATE,
        )
        self.log("project field", True, TARGET_DATE)
        return self.project_fields(project_id)

    def project_items(self, project_id: str) -> dict[str, dict]:
        query = (
            "query($id: ID!, $first: Int!, $after: String) { node(id: $id) { ... on ProjectV2 {"
            " items(first: $first, after: $after) { pageInfo { hasNextPage endCursor } nodes { id"
            " content { ... on Issue { id } ... on PullRequest { id } }"
            ' target: fieldValueByName(name: "' + TARGET_DATE + '") {'
            " ... on ProjectV2ItemFieldDateValue { date } }"
            ' status: fieldValueByName(name: "Status") {'
            " ... on ProjectV2ItemFieldSingleSelectValue { name } } } } } } }"
        )

        def page(after):
            return graphql(query, id=project_id, first=ih.PAGE_SIZE, after=after)["node"]["items"]

        items = ih._pages(page)
        return {it["content"]["id"]: it for it in items if it.get("content")}

    def ensure_items(self, proj: dict, issues: list[dict]) -> None:
        fields = self.ensure_target_date_field(proj["id"])
        items = self.project_items(proj["id"])
        target = fields[TARGET_DATE]
        status = fields.get("Status")
        todo = next(
            (o["id"] for o in (status or {}).get("options", []) if o["name"] == "Todo"), None
        )
        for issue in issues:
            item = items.get(issue["node_id"])
            if item:
                self.log("project item", False, f"#{issue['number']}")
            else:
                try:
                    data = graphql(
                        "mutation($p: ID!, $c: ID!) { addProjectV2ItemById(input:"
                        " {projectId: $p, contentId: $c}) { item { id } } }",
                        p=proj["id"],
                        c=issue["node_id"],
                    )
                    item = {"id": data["addProjectV2ItemById"]["item"]["id"]}
                    self.log("project item", True, f"#{issue['number']}")
                except GhError as exc:
                    # Adding a parent makes GitHub add its sub-issues by itself, so
                    # sub-issues go first; if GitHub still won the race, the item
                    # exists and is reused once the listing shows it.
                    if "already exists" not in str(exc):
                        raise
                    for _ in range(10):
                        items = self.project_items(proj["id"])
                        if issue["node_id"] in items:
                            break
                        time.sleep(2)
                    item = items[issue["node_id"]]
                    self.log("project item", False, f"#{issue['number']} (added by GitHub)")
            due = self.plan["due"]
            if due and (item.get("target") or {}).get("date") != due:
                self.set_field(proj["id"], item["id"], target["id"], f'date: "{due}"')
            if todo and not item.get("status"):
                self.set_field(
                    proj["id"], item["id"], status["id"], f'singleSelectOptionId: "{todo}"'
                )

    def set_field(self, project_id: str, item_id: str, field_id: str, value: str) -> None:
        graphql(
            "mutation($p: ID!, $i: ID!, $f: ID!) { updateProjectV2ItemFieldValue(input:"
            " {projectId: $p, itemId: $i, fieldId: $f, value: {%s}}) { projectV2Item { id } } }"
            % value,
            p=project_id,
            i=item_id,
            f=field_id,
        )

    def ensure_single(self) -> dict:
        """The one issue of a one-issue plan, matched by title and marker, open or closed."""
        issue = self.plan["issues"][0]
        hit = next(
            (
                i
                for i in ih.all_issues(self.repo)
                if i["title"] == issue["title"] and SINGLE_MARKER in (i.get("body") or "")
            ),
            None,
        )
        if hit:
            self.log("issue", False, f"#{hit['number']} {hit['title']}")
            return hit
        new = self.create_issue(
            issue["title"], single_body(self.plan, issue), labels_for(issue["priority"]), None
        )
        self.log("issue", True, f"#{new['number']} {new['title']}")
        return new

    def run(self) -> dict:
        print("plan-issues - APPLY")
        self.ensure_labels()
        if self.plan["milestone"] is None:
            issue = self.ensure_single()
            if self.plan["project"]:
                self.ensure_items(self.ensure_project(self.plan["project"]), [issue])
            return {"milestone": None, "parent": None, "issues": [issue["number"]]}
        milestone = self.ensure_milestone()
        parent, subs = self.ensure_issues(milestone)
        self.ensure_links(parent, subs)
        self.ensure_refs(subs)
        self.ensure_blocked_by(subs)
        if self.plan["project"]:
            proj = self.ensure_project(self.plan["project"])
            self.ensure_items(proj, [*subs, parent])
        else:
            print("  project: none (plan has no Project: line); no items added")
        return {
            "milestone": milestone,
            "parent": parent["number"],
            "issues": [s["number"] for s in subs],
        }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, help="owner/name")
    ap.add_argument("--plan", required=True, type=Path)
    ap.add_argument("--spec", type=Path, help="spec.md; default: spec.md beside the plan")
    ap.add_argument("--milestone", help="override the plan's milestone title")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if not args.plan.is_file():
        print(f"materialize: no such plan: {args.plan}", file=sys.stderr)
        return 2
    spec = args.spec or args.plan.with_name("spec.md")
    plan = load_plan(args.plan, spec if spec.is_file() else None, args.milestone)

    if not args.apply:
        dry_run(plan, args.repo)
        return 0
    for w in plan["warnings"]:
        print(f"  warning: {w}")
    try:
        scopes = token_scopes() if plan["project"] else None
        if scopes is not None and "project" not in scopes:
            print(
                "materialize: the gh token lacks the 'project' scope that the Project step"
                " needs; nothing was created. Run:\n  gh auth refresh -h github.com -s project",
                file=sys.stderr,
            )
            return 1
        result = Applier(args.repo, plan).run()
        if result["milestone"] is None:
            print(f"\nplan-issues - APPLIED  one-issue plan: #{result['issues'][0]}")
        else:
            print(f"\nplan-issues - APPLIED  milestone #{result['milestone']} {plan['milestone']}")
            print(f"  parent:  #{result['parent']}")
        print(f"  issues:  {', '.join(f'#{n}' for n in result['issues'])}")
        checked_at = ih.now_utc()
        issues = ih.load(args.repo, None, plan["milestone"])
        if result["milestone"] is None:
            issues = [i for i in issues if i["number"] in result["issues"]]
        print()
        print(
            ih.render(
                f"{args.repo}, milestone '{plan['milestone']}'"
                if plan["milestone"]
                else f"{args.repo}, issue #{result['issues'][0]}",
                checked_at,
                issues,
                ih.check(issues),
            )
        )
    except GhError as exc:
        print(f"materialize: {exc}\nRe-run picks up where this stopped.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
