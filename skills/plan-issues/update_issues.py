#!/usr/bin/env python3
"""Bring the open issues and the milestone in line with a plan that changed.

    update_issues.py --repo <owner/name> --plan <plan.md> [--spec <spec.md>]
                     [--milestone <title>] [--overwrite N ...] [--keep N ...] [--apply]

Without --apply it reads GitHub, prints each change and writes nothing. With
--apply it creates the plan's new issues, updates title, text, priority label
and "blocked by" links of the open ones and the milestone's description and due
date, and closes as not planned each issue whose key left the plan. A removal
needs an entry in the plan's `## Changes` that names the key:

    - 2026-12-28: <what was learned, evidence, what changed, who approved>

It writes nothing at all while a change would overwrite a text that a person
edited on GitHub, touch an issue an agent works on (its branch `issue-<N>`
exists), or replace a text written before texts carried a hash. For each of
these, `--overwrite` takes the plan's version and `--keep` leaves the issue as it
is; both take issue numbers and the word `milestone`. An edited text that the
plan did not change since is kept without asking. `Blocked:` notes stay. So do
`Waits for:` lines: once an issue exists, the line is kept on GitHub, and adding, changing
or removing it in the plan does not reach the issue. Closed issues and issues the plan
steps did not create are never touched.

Exit status: 0 done or nothing to do, 1 a decision or a recorded reason is
missing, or `gh` failed, 2 usage error. Stdlib plus `gh`; reuses materialize.py.
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import materialize as mz  # noqa: E402

ih, check_plan = mz.ih, mz.check_plan

CLAIM_REF = re.compile(r"refs/heads/issue-(\d+)$")
FOOTER_PLAN = re.compile(r"\*\*Plan reference\*\*: `([^`]+)`")
BLOCKED_BY = re.compile(r"^Blocked by:.*$", re.M)
CHANGE = re.compile(r"^- (?=\d{4}-\d{2}-\d{2}\b)", re.M)


def compare_texts(wanted: str, current: str, written: str | None) -> str:
    """Three hashes: the plan's text, GitHub's, and the one last written there.

    'same', 'kept' (edited on GitHub while the plan's text stayed as it was), 'take' (only the
    plan changed) or 'ask' (both changed, or nobody knows)."""
    if wanted == current:
        return "same"
    if wanted == written:
        return "kept"
    return "take" if current == written else "ask"


def marked(body: str, text_hash: str) -> str:
    """The body as it is, with `text_hash` recorded as the plan's version."""
    return f"{mz.TEXT_MARKER.format(text_hash)}\n{mz.TEXT_LINE.sub('', body)}"


def same_plan(body: str, plan: Path) -> bool:
    """Whether the issue's footer names this plan file, however its path was written."""
    m = FOOTER_PLAN.search(body)
    tail = Path(m.group(1)).parts[-2:] if m else ()
    return bool(tail) and plan.resolve().parts[-len(tail) :] == tail


def recorded_changes(plan: Path) -> list[str]:
    """The dated entries of the plan's `## Changes`."""
    text = ih.section(plan.read_text(), "Changes") or ""
    return [entry.strip() for entry in CHANGE.split(text)[1:]]


def reason_for(name: str, changes: list[str]) -> str | None:
    named = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")
    return next((entry for entry in reversed(changes) if named.search(entry)), None)


def show_diff(old: str, new: str) -> None:
    lines = difflib.unified_diff(mz.text_lines(old), mz.text_lines(new), lineterm="", n=0)
    for line in list(lines)[2:]:
        if not line.startswith("@@"):
            print(f"      {line}")


class Updater(mz.Applier):
    def __init__(self, repo: str, plan: dict, overwrite: set[str], keep: set[str]):
        super().__init__(repo, plan)
        self.overwrite, self.keep = overwrite, keep
        self.undecided: list[str] = []
        self.milestone: dict | None = None
        self.milestone_change: dict = {}
        self.removed: list[dict] = []  # open issues of this plan file that the plan dropped
        self.claimed = {
            m.group(1)
            for ref in mz.rest_list(f"repos/{repo}/git/matching-refs/heads/issue-")
            if (m := CLAIM_REF.search(ref["ref"]))
        }

    # -- comparing: reads only

    def find(self) -> None:
        """Sets the milestone, `made` (the issue of each plan entry, or None) and `removed`."""
        if self.plan["milestone"] is None:
            self.made = [self.find_single()]
            if self.made == [None]:
                raise mz.GhError("no issue of this plan exists; run materialize.py --apply first")
            planned = self.made
        else:
            title = self.plan["milestone"]
            listed = mz.rest_list(f"repos/{self.repo}/milestones?state=open&per_page=100")
            self.milestone = next((m for m in listed if m["title"] == title), None)
            if self.milestone is None or self.milestone["state"] != "open":
                raise mz.GhError(f"no open milestone '{title}'; run materialize.py --apply first")
            planned = [
                i
                for i in self.milestone_issues(self.milestone["number"])
                if ih.PLAN_MARKER in (i.get("body") or "")
            ]
            self.made = mz.match_issues(self.plan["issues"], planned)
            matched = {i["number"] for i in self.made if i}
            for issue in planned:
                if issue["number"] in matched or issue["state"] != "open":
                    continue
                if same_plan(issue["body"], self.plan["path"]):
                    self.removed.append(issue)
                else:
                    print(f"  note    #{issue['number']} {issue['title']}: another plan's, left")
        known = {str(i["number"]) for i in planned} | {"milestone"}
        if unknown := (self.overwrite | self.keep) - known:
            raise mz.GhError(f"--overwrite or --keep names no issue of this plan: {unknown}")

    def undecided_because(self, name: str, edited: bool) -> list[str]:
        """Why a change to issue `name` needs --overwrite or --keep; empty when it does not."""
        if name in self.overwrite | self.keep:
            return []
        why = ["its text was edited on GitHub, or dates from before the text marker"] * edited
        if name in self.claimed:
            why.append(f"an agent works on it (branch issue-{name})")
        return why

    def numbers(self) -> dict[int, int]:
        """Plan number -> GitHub number, of the issues that exist."""
        return {i["number"]: m["number"] for i, m in zip(self.plan["issues"], self.made) if m}

    def plan_body(self, issue: dict, current: str) -> str:
        """The plan's text for an issue, with the `Blocked:` notes and `Waits for:` lines
        that `current` carries."""
        write = mz.issue_body if self.milestone else mz.single_body
        body = mz.rewrite_refs(write(self.plan, issue), self.numbers())
        head, footer = body.split(mz.FOOTER, 1)
        head = mz.split_waits(head)[0]  # a wait that is over on GitHub must not come back
        lines = current.replace("\r\n", "\n").split("\n")
        notes = "".join(f"\n{ln}\n" for ln in lines if mz.BLOCKED_LINE.match(ln))
        notes += "".join(f"\n{held}\n" for held in mz.split_waits(current)[1])
        return mz.stamp(f"{head}{notes}{mz.FOOTER}{footer}")

    def new_body(self, issue: dict, current: str, take: bool) -> str:
        """The plan's version, or the current text with its place in the plan and the hash
        of the version it was compared with, so that the same question is not asked again."""
        wanted = self.plan_body(issue, current)
        if take:
            return wanted
        if self.milestone:  # next-issue takes the issues in this order
            place = f" - Issue {issue['number']} in milestone "
            current = re.sub(r"(?<=`) - Issue \d+ in milestone (?=`)", place, current)
        wanted_hash = mz.text_hash(wanted)
        return current if mz.written_hash(current) == wanted_hash else marked(current, wanted_hash)

    def compare_issue(self, issue: dict, hit: dict | None) -> dict:
        """The changes to one issue. `take`: its text, title, label and links follow the plan."""
        if hit is None:
            print(f"  new     issue {issue['number']} - {issue['title']}")
            return {}
        name, text = str(hit["number"]), f"#{hit['number']} {issue['title']}"
        if hit["state"] != "open":
            print(f"  closed  {text}: left as it is")
            return {}
        current = hit.get("body") or ""
        wanted = mz.text_hash(self.plan_body(issue, current))
        state = compare_texts(wanted, mz.text_hash(current), mz.written_hash(current))
        asked: dict = {"title": issue["title"]} if hit["title"] != issue["title"] else {}
        if state != "kept":
            asked |= self.label_change(issue, hit, current)
            asked |= self.link_change(issue, hit, current)
        take = state in ("take", "ask")
        if not take and not asked:
            print(f"  {'kept' if state == 'kept' else 'same':<7} {text}")
            return {"take": False}
        if name in self.keep:
            print(f"  keep    {text}")
            return {"take": False}
        if why := self.undecided_because(name, state == "ask"):
            self.undecided.append(f"{text}: {'; '.join(why)}")
        print(f"  change  {text}: {', '.join([*(['text'] if take else []), *asked])}")
        if take:
            show_diff(current, self.plan_body(issue, current))
        return {"take": take, **asked}

    def label_change(self, issue: dict, hit: dict, current: str) -> dict:
        """The priority label follows the plan unless a person chose another one on GitHub."""
        found = (check_plan.PRIORITY.match(ln.rstrip()) for ln in current.splitlines())
        old = mz.labels_for(next((m.group(1) for m in found if m), None))
        new = mz.labels_for(issue["priority"])
        if old == new or not new:
            return {}
        listed = mz.rest_list(f"repos/{self.repo}/issues/{hit['number']}/labels?per_page=100")
        have = [lb["name"] for lb in listed]
        priority = [n for n in have if n.lower().startswith("priority:")]
        if [n.lower() for n in priority] != old:
            return {}
        return {"labels": [n for n in have if n not in priority] + new}

    def link_change(self, issue: dict, hit: dict, current: str) -> dict:
        """`block`: plan numbers GitHub does not link yet. `unblock`: links that the old text
        named and the plan dropped; a link that a person added stays."""
        numbers = self.numbers()
        path = f"repos/{self.repo}/issues/{hit['number']}/dependencies/blocked_by"
        have = {b["number"]: b["id"] for b in mz.rest_list(f"{path}?per_page=100")}
        named = {int(n) for ln in BLOCKED_BY.findall(current) for n in re.findall(r"#(\d+)", ln)}
        dropped = (named & have.keys()) - {numbers.get(b) for b in issue["blocked_by"]}
        added = [b for b in issue["blocked_by"] if numbers.get(b) not in have]
        out: dict = {"block": added} if added else {}
        return out | ({"unblock": [have[n] for n in sorted(dropped)]} if dropped else {})

    def compare_milestone(self) -> dict:
        due, have = self.plan["due"], (self.milestone.get("due_on") or "")[:10] or None
        current = self.milestone.get("description") or ""
        # A plan without `Due:` sets no date, so the one on GitHub counts as its own.
        wanted = mz.milestone_description({**self.plan, "due": due or have})
        wanted_hash = mz.written_hash(wanted)
        state = compare_texts(wanted_hash, mz.text_hash(current, have), mz.written_hash(current))
        if state in ("same", "kept"):
            return {}
        text = f"milestone {self.plan['milestone']}"
        if "milestone" in self.keep:
            print(f"  keep    {text}")
            text = mz.TEXT_LINE.sub("", current).rstrip()
            return {"description": f"{text}\n\n{mz.TEXT_MARKER.format(wanted_hash)}"}
        if why := self.undecided_because("milestone", state == "ask"):
            self.undecided.append(f"{text}: {'; '.join(why)}")
        print(f"  change  {text}: due {due or have or 'none'}")
        show_diff(current, wanted)
        return {"description": wanted} | ({"due_on": f"{due}T12:00:00Z"} if due != have else {})

    def compare_removed(self) -> list[dict]:
        """The dropped issues to close, each with the recorded reason."""
        recorded, closing = recorded_changes(self.plan["path"]), []
        for issue in self.removed:
            name, text = str(issue["number"]), f"#{issue['number']} {issue['title']}"
            if name in self.keep:
                print(f"  keep    {text}: not in the plan")
                continue
            edited = mz.written_hash(issue["body"]) != mz.text_hash(issue["body"])
            if why := self.undecided_because(name, edited):
                self.undecided.append(f"{text}: {'; '.join(why)}")
            key = mz.key_of(issue) or f"#{name}"
            reason = reason_for(key, recorded)
            if reason is None:
                self.undecided.append(
                    f"{text}: no dated entry of the plan's '## Changes' says why '{key}' is gone"
                )
            print(f"  close   {text}: not planned")
            closing.append({**issue, "reason": reason})
        return closing

    def compare(self) -> None:
        self.find()
        if self.milestone:
            self.milestone_change = self.compare_milestone()
        pairs = zip(self.plan["issues"], self.made)
        self.changes = [self.compare_issue(issue, hit) for issue, hit in pairs]
        self.removed = self.compare_removed()

    # -- writing

    def write(self) -> None:
        self.ensure_labels()
        if self.milestone_change:
            path = f"repos/{self.repo}/milestones/{self.milestone['number']}"
            mz.rest(path, "PATCH", **self.milestone_change)
        for i, issue in enumerate(self.plan["issues"]):
            if self.made[i] is None:
                self.made[i] = self.create_planned(issue, self.milestone["number"])
                self.changes[i] = {"take": True, "block": issue["blocked_by"]}
        by_plan = {i["number"]: m for i, m in zip(self.plan["issues"], self.made)}
        for issue, made, change in zip(self.plan["issues"], self.made, self.changes):
            if change:
                self.write_issue(issue, made, change, by_plan)
        for issue in self.removed:
            path = f"repos/{self.repo}/issues/{issue['number']}"
            text = f"Closed as not planned: the plan changed.\n\n{issue['reason']}"
            mz.rest(f"{path}/comments", "POST", body=text)
            mz.rest(path, "PATCH", state="closed", state_reason="not_planned")
        if self.plan["project"]:
            still_open = [m for m in self.made if m["state"] == "open"]
            self.ensure_items(self.ensure_project(self.plan["project"]), still_open)

    def write_issue(self, issue: dict, made: dict, change: dict, by_plan: dict) -> None:
        """Links first: which ones to remove is read from the old text, so that a run that
        stops in between finds them again."""
        path = f"repos/{self.repo}/issues/{made['number']}"
        for number in change.get("block", ()):
            blocker = by_plan[number]["id"]
            mz.rest(f"{path}/dependencies/blocked_by", "POST", issue_id=blocker)
        for blocker in change.get("unblock", ()):
            mz.rest(f"{path}/dependencies/blocked_by/{blocker}", "DELETE")
        fields = {k: change[k] for k in ("title", "labels") if k in change}
        current = made.get("body") or ""
        body = self.new_body(issue, current, change["take"])
        if body != current:
            fields["body"] = body
        if fields:
            mz.rest(path, "PATCH", **fields)

    def update(self, apply: bool) -> int:
        print(f"plan-issues - UPDATE{'' if apply else ' (dry run)'}")
        self.compare()
        if self.undecided:
            print(
                "update_issues: nothing written; decide these first (--overwrite N takes the"
                " plan's version, --keep N leaves the issue):\n  " + "\n  ".join(self.undecided),
                file=sys.stderr,
            )
            return 1
        if apply:
            self.write()
        print("\nplan-issues - UPDATED" if apply else "\nRe-run with --apply to write this.")
        return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, help="owner/name")
    ap.add_argument("--plan", required=True, type=Path)
    ap.add_argument("--spec", type=Path, help="spec.md; default: spec.md beside the plan")
    ap.add_argument("--milestone", help="override the plan's milestone title")
    ap.add_argument("--overwrite", nargs="+", default=[], metavar="N")
    ap.add_argument("--keep", nargs="+", default=[], metavar="N")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if not args.plan.is_file():
        print(f"update_issues: no such plan: {args.plan}", file=sys.stderr)
        return 2
    overwrite, keep = ({n.lstrip("#") for n in given} for given in (args.overwrite, args.keep))
    if both := overwrite & keep:
        print(f"update_issues: both --overwrite and --keep: {sorted(both)}", file=sys.stderr)
        return 2
    spec = args.spec or args.plan.with_name("spec.md")
    plan = mz.load_plan(args.plan, spec if spec.is_file() else None, args.milestone)
    try:
        return Updater(args.repo, plan, overwrite, keep).update(args.apply)
    except mz.GhError as exc:
        print(f"update_issues: {exc}\nRe-run picks up where this stopped.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
