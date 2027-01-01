#!/usr/bin/env python3
"""Project a plan.md onto GitHub: milestone, issues, labels, blocked-by links, Project.

    materialize.py --repo <owner/name> --plan <plan.md> [--spec <spec.md>]
                   [--milestone <title>] [--apply]

Without --apply it prints what it would do and touches nothing. With --apply it
creates or reuses, in order: the `priority:` labels, the milestone with its due
date and a description holding the spec's objective, reasons, numbered acceptance
criteria, exclusions and path, one issue per plan
issue, the "blocked by" links from each `Blocked by:` line, and the Project with
its Status and Target date fields and one item per issue. Once every issue
exists, it rewrites plan references (`Issue 2`, `Issues 2-4`, `Issues 2 and 3`)
in their bodies to GitHub numbers, leaving the `Plan reference` footer, code
spans and quoted text as written. It creates no parent issue; in a milestone an
earlier version gave one, the parent is left as it is and never taken for a
plan issue.
Every step matches existing objects (labels case-insensitively, issues by key,
items by content) before creating anything, so a re-run creates nothing. The
plan's `Key:` is written into the issue body as a marker, so an issue whose title
changed in the plan is retitled. An issue without a marker is matched by title
and given one. Each text it writes carries a hash of itself, by which
update_issues.py, the script for a changed plan, tells whether a person edited it
since. It ends with the issue_hygiene.py report for the milestone.

Stdlib plus `gh`. Reuses ../decompose/check_plan.py and
../backlog-review/issue_hygiene.py by relative path.
"""

from __future__ import annotations

import argparse
import hashlib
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
from issue_waits import waits  # noqa: E402

SINGLE_MARKER = "<!-- plan-issues:single -->"  # a one-issue plan: no milestone
# The plan issue's `Key:`, on a line of its own; people's edits may leave CRLF line ends.
KEY_MARKER = "<!-- plan-issues:key={} -->"
KEY_LINE = re.compile(rf"^{KEY_MARKER.format(f'({check_plan.SLUG.pattern})')}\s*$", re.M)
# A hash of the text as written here. A text that no longer matches was edited on GitHub.
TEXT_MARKER = "<!-- plan-issues:text={} -->"
TEXT_LINE = re.compile(rf"^{TEXT_MARKER.format('([0-9a-f]{12})')}\s*$\n?", re.M)
OWN_MARKER = re.compile(r"<!-- plan-issues\b[^>]*-->\s*$")
BLOCKED_LINE = re.compile(r"Blocked: *\S")  # a worker's note that it waits; not plan text
LABEL_COLORS = {"p0": "b60205", "p1": "d93f0b", "p2": "fbca04"}
TARGET_DATE = "Target date"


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


# What the milestone states beside its objective. An issue's `Covers: 1, 3` names these criteria.
MILESTONE_SECTIONS = ("Why", "Acceptance criteria", "Out of scope")


def milestone_sections(spec: Path | None) -> str:
    text = spec.read_text() if spec and spec.is_file() else ""
    found = ((name, ih.section(text, name)) for name in MILESTONE_SECTIONS)
    return "".join(f"\n\n### {name}\n\n{b.strip()}" for name, b in found if ih.has_content(b))


def load_plan(plan_path: Path, spec: Path | None, milestone: str | None) -> dict:
    lines = plan_path.read_text().splitlines()
    errors = check_plan.check(lines)
    if errors:
        raise SystemExit("materialize: plan fails check_plan.py:\n  " + "\n  ".join(errors))
    parsed = check_plan.parse(lines)
    fields = parsed["fields"]
    title = milestone or (parsed["milestones"][0][1] if parsed["milestones"] else None)
    return {
        "path": plan_path,
        "warnings": check_plan.contract_warnings(lines),
        "milestone": title,
        "due": fields.get("Due"),
        "assignee": fields.get("Assignee"),
        "project": fields.get("Project"),
        "objective": objective(spec, lines) + milestone_sections(spec),
        "spec": spec,
        "issues": parsed["issues"],
    }


def split_waits(text: str) -> tuple[str, list[str]]:
    """The text without its `Waits for:` lines, and those lines as they are written."""
    lines, held = text.replace("\r\n", "\n").split("\n"), []
    for wait in reversed(waits(text)):
        held.insert(0, "\n".join(lines[wait.first : wait.last + 1]))
        del lines[wait.first : wait.last + 1]
    return "\n".join(lines), held


def text_lines(body: str) -> list[str]:
    """The lines of an issue or milestone text that come from the plan: without markers,
    the plan reference footer, `Blocked:` notes, `Waits for:` lines, blank lines and
    trailing blanks."""
    head = split_waits(body.replace("\r\n", "\n").split(FOOTER, 1)[0])[0]
    lines = (line.rstrip() for line in head.split("\n"))
    return [ln for ln in lines if ln and not OWN_MARKER.match(ln) and not BLOCKED_LINE.match(ln)]


def text_hash(body: str, due: str | None = None) -> str:
    text = "\n".join([*text_lines(body), *([f"due {due}"] if due else [])])
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def written_hash(body: str) -> str | None:
    """The hash of the text the plan steps last wrote here; None in an older issue."""
    m = TEXT_LINE.search(body)
    return m.group(1) if m else None


def stamp(body: str) -> str:
    """An issue body with the hash of its text."""
    return f"{TEXT_MARKER.format(text_hash(body))}\n{TEXT_LINE.sub('', body)}"


def milestone_description(plan: dict) -> str:
    """What the milestone is for and when it is done, and where the spec and plan live."""
    spec = f"Spec: `{plan['spec']}`\n" if plan["spec"] else ""
    text = f"{plan['objective']}\n\n{spec}Plan: `{plan['path']}`"
    return f"{text}\n\n{TEXT_MARKER.format(text_hash(text, plan['due']))}"


def with_key(body: str, key: str | None) -> str:
    return f"{KEY_MARKER.format(key)}\n{body}" if key else body


def key_of(made: dict) -> str | None:
    """The key in a GitHub issue's body; None for one made before keys, or by hand."""
    m = KEY_LINE.search(made.get("body") or "")
    return m.group(1) if m else None


def match_issues(planned: list[dict], existing: list[dict]) -> list[dict | None]:
    """The existing issue of each plan issue, None where there is none.

    By key; else by title, when the issue or the plan entry has no key. Raises when
    the match is ambiguous: a plan key on two issues, or a title whose issue carries a key
    the plan does not have, which means the plan's key was changed.
    """
    plan_keys = {issue["key"] for issue in planned if issue["key"]}
    by_key: dict[str, dict] = {}
    for made in existing:
        key = key_of(made)
        if key not in plan_keys:
            continue
        if key in by_key:
            raise GhError(
                f"#{by_key[key]['number']} and #{made['number']} both carry the key '{key}';"
                " remove the marker line from the one the plan does not mean"
            )
        by_key[key] = made
    by_title = {made["title"]: made for made in existing}
    unkeyed = {made["title"]: made for made in existing if not key_of(made)}
    out: list[dict | None] = []
    for issue in planned:
        key, title = issue["key"], issue["title"]
        if key is None:
            out.append(by_title.get(title))
            continue
        hit = by_key.get(key) or unkeyed.pop(title, None)
        other = by_title.get(title)
        if hit is None and other and key_of(other) and key_of(other) not in plan_keys:
            raise GhError(
                f"#{other['number']} '{title}' carries the key '{key_of(other)}', the plan says"
                f" '{key}'; restore the key in the plan, or give a new issue another title"
            )
        out.append(hit)
    return out


def issue_body(plan: dict, issue: dict) -> str:
    body = "\n".join(issue["body"])
    text = (
        f"{ih.PLAN_MARKER}\n{body}\n\n---\n\n**Plan reference**: `{plan['path']}` - "
        f"Issue {issue['number']} in milestone `{plan['milestone']}`."
    )
    return stamp(with_key(text, issue["key"]))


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
    footer = f"**Plan reference**: `{plan['path']}` - one-issue plan."
    return stamp(with_key(f"{SINGLE_MARKER}\n{body}\n\n---\n\n{footer}", issue["key"]))


def labels_for(priority: str | None) -> list[str]:
    return [f"priority:{priority.lower()}"] if priority else []


# --------------------------------------------------------------------------- dry run


def dry_run(plan: dict, repo: str) -> None:
    who = plan["assignee"] or "none (no Assignee: line)"
    print("plan-issues - DRY RUN")
    print(f"  plan:      {plan['path']}")
    print(f"  repo:      {repo}")
    if plan["milestone"] is None:
        print("  milestone: none (one-issue plan: one issue, no milestone)")
    else:
        print(f"  milestone: {plan['milestone']}  due {plan['due'] or 'none (no Due: line)'}")
        print(f"  milestone description: objective, criteria; spec {plan['spec'] or 'none'}")
    print(f"  assignee:  {who}")
    print(
        f"  project:   {plan['project'] or 'none (no Project: line)'}"
        + (f" (fields Status, {TARGET_DATE})" if plan["project"] else "")
    )
    for issue in plan["issues"]:
        labels = ", ".join(labels_for(issue["priority"])) or "no priority label"
        print(
            f"    issue {issue['number']} - {issue['title']}  ({labels}; "
            f"key {issue['key'] or 'none'}; "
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
        description = milestone_description(self.plan)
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
            if not (ms.get("description") or "").strip():
                rest(
                    f"repos/{self.repo}/milestones/{ms['number']}",
                    "PATCH",
                    description=description,
                )
                print("  set     milestone description: objective and spec")
            return ms["number"]
        fields = {"title": title, "description": description}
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

    def reuse_issue(self, issue: dict, hit: dict) -> dict:
        """The matched issue, given the plan's title and, when it has none, the plan's key."""
        changes = {}
        if hit["title"] != issue["title"]:
            changes["title"] = issue["title"]
        if issue["key"] and not key_of(hit):
            changes["body"] = with_key(hit.get("body") or "", issue["key"])
        self.log("issue", False, f"#{hit['number']} {issue['title']}")
        if not changes:
            return hit
        rest(f"repos/{self.repo}/issues/{hit['number']}", "PATCH", **changes)
        if "title" in changes:
            print(f"  set     issue title: #{hit['number']}, was '{hit['title']}'")
        if "body" in changes:
            print(f"  set     issue key: #{hit['number']} {issue['key']}")
        return {**hit, **changes}

    def ensure_issues(self, milestone: int) -> list[dict]:
        """One issue per plan issue, matched in the milestone, open or closed.
        A parent issue an earlier version created is never matched."""
        existing = [
            i
            for i in self.milestone_issues(milestone)
            if ih.PARENT_MARKER not in (i.get("body") or "")
        ]
        return [
            self.reuse_issue(issue, hit) if hit else self.create_planned(issue, milestone)
            for issue, hit in zip(self.plan["issues"], match_issues(self.plan["issues"], existing))
        ]

    def create_planned(self, issue: dict, milestone: int) -> dict:
        new = self.create_issue(
            issue["title"], issue_body(self.plan, issue), labels_for(issue["priority"]), milestone
        )
        self.log("issue", True, f"#{new['number']} {new['title']}")
        return new

    def ensure_refs(self, issues: list[dict]) -> None:
        """Rewrite plan issue numbers to GitHub numbers; edit only bodies that change."""
        numbers = {i["number"]: m["number"] for i, m in zip(self.plan["issues"], issues)}
        print("  number map: " + ", ".join(f"Issue {p} -> #{g}" for p, g in numbers.items()))
        for made in issues:
            body = made.get("body") or ""
            new = rewrite_refs(body, numbers)
            if new != body and written_hash(body) == text_hash(body):
                new = stamp(new)
            if new == body:
                self.log("reference rewrite", False, f"#{made['number']} (no change)")
                continue
            rest(f"repos/{self.repo}/issues/{made['number']}", "PATCH", body=new)
            made["body"] = new
            self.log("reference rewrite", True, f"#{made['number']}")

    def ensure_blocked_by(self, issues: list[dict]) -> None:
        by_plan = {i["number"]: m for i, m in zip(self.plan["issues"], issues)}
        for issue, made in zip(self.plan["issues"], issues):
            if not issue["blocked_by"]:
                continue
            path = f"repos/{self.repo}/issues/{made['number']}/dependencies/blocked_by"
            have = {i["number"] for i in rest_list(f"{path}?per_page=100")}
            for b in issue["blocked_by"]:
                blocker = by_plan[b]
                text = f"#{made['number']} blocked by #{blocker['number']}"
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
                    # GitHub adds an item by itself in some cases (the sub-issues of an
                    # added parent, a Project workflow that auto-adds); the item then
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

    def find_single(self) -> dict | None:
        """The issue of a one-issue plan, matched among the repo's one-issue plans, open
        or closed. Those plans choose their keys independently, so a key match under another
        title is trusted only when the issue names this plan file."""
        issue = self.plan["issues"][0]
        existing = [i for i in ih.all_issues(self.repo) if SINGLE_MARKER in (i.get("body") or "")]
        (hit,) = match_issues([issue], existing)
        if hit:
            same_plan = f"**Plan reference**: `{self.plan['path']}`" in hit["body"]
            if hit["title"] != issue["title"] and not same_plan:
                raise GhError(
                    f"#{hit['number']} '{hit['title']}' has the key '{issue['key']}' from another"
                    " plan file; choose another key, or if it is this issue, retitle it on GitHub"
                )
        return hit

    def ensure_single(self) -> dict:
        issue = self.plan["issues"][0]
        if hit := self.find_single():
            return self.reuse_issue(issue, hit)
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
            return {"milestone": None, "issues": [issue["number"]]}
        milestone = self.ensure_milestone()
        issues = self.ensure_issues(milestone)
        self.ensure_refs(issues)
        self.ensure_blocked_by(issues)
        if self.plan["project"]:
            self.ensure_items(self.ensure_project(self.plan["project"]), issues)
        else:
            print("  project: none (plan has no Project: line); no items added")
        return {"milestone": milestone, "issues": [i["number"] for i in issues]}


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
