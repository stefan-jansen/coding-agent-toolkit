#!/usr/bin/env python3
"""Put every open issue of a repo or Project in one class, and apply approved actions.

    backlog_review.py report (--repo owner/name | --project owner/number)
                             [--out report.md] [--json] [--now ISO-TIME]
    backlog_review.py apply --repo owner/name ACTION [ACTION ...]

Classes, first match wins:
  likely-duplicate  its normalised title shares at least 60% of its words
                    (Jaccard) with an older open issue's in the same repo;
                    identical normalised titles score 1
  stale             no activity for 30 days, or open past its milestone's due date
  missing-fields    issue_hygiene.py reports a violation
  complete          none of the above

Activity is the issue's creation, a body edit, or a timeline event (comment,
label, assignment, milestone, rename, reference, sub-issue link) by a person; a
bot's comment or event is not activity. The report also lists open milestones
past their due date, proposes one action per flagged issue, and appends
reconcile.py's findings: lifecycle states of issues, PRs, branches and
milestones that contradict each other (report-only).

ACTION is `duplicate:N:M` (comment "Duplicate of #M", close N as a duplicate)
or `close:N` (close N as not planned). apply re-reads every named issue and
refuses all actions, changing nothing, if any one names an issue that is not
open.

Exit status: report 0; apply 0, or 1 on a refused action; 2 on a gh or usage error.
Stdlib plus `gh`; reuses issue_hygiene.py and reconcile.py beside it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import issue_hygiene as ih  # noqa: E402
import reconcile  # noqa: E402
from issue_hygiene import parse_time, past_due  # noqa: E402

CLASSES = ("likely-duplicate", "stale", "missing-fields", "complete")
JACCARD = 0.6
STALE_DAYS = 30
ACTION = re.compile(r"^(?:duplicate:(\d+):(\d+)|close:(\d+))$")


def words(title: str) -> set[str]:
    return set(re.sub(r"[^a-z0-9]+", " ", title.lower()).split())


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def is_bot(who: dict | None) -> bool:
    return bool(who) and (who.get("__typename") == "Bot" or who.get("login", "").endswith("[bot]"))


def last_activity(issue: dict) -> datetime:
    """Latest moment a person touched the issue; bots do not count."""
    times = [issue["createdAt"]]
    if issue.get("lastEditedAt") and not is_bot(issue.get("editor")):
        times.append(issue["lastEditedAt"])
    for item in (issue.get("timelineItems") or {}).get("nodes", []):
        who = item.get("author") or item.get("actor")
        if item.get("createdAt") and who and not is_bot(who):
            times.append(item["createdAt"])
    return max(parse_time(t) for t in times)


def key(issue: dict) -> tuple[str, int]:
    return issue["repository"]["nameWithOwner"], issue["number"]


def ref(issue: dict, scope_repo: str | None) -> str:
    repo, number = key(issue)
    return f"#{number}" if repo == scope_repo else f"{repo}#{number}"


def classify(issues: list[dict], now: datetime, scope_repo: str | None = None) -> list[dict]:
    """One entry per open issue: class, detail and proposed action."""
    older = sorted(issues, key=key)
    tokens = {key(i): words(i["title"]) for i in older}
    missing: dict[tuple[str, int], list[str]] = {}
    for v in ih.check(issues):
        missing.setdefault((v["repo"], v["number"]), []).append(v["field"])
    out = []
    for idx, issue in enumerate(older):
        k = key(issue)
        entry = {
            "repo": k[0],
            "number": k[1],
            "title": issue["title"],
            "url": issue.get("url"),
        }
        same_repo = [o for o in older[:idx] if key(o)[0] == k[0]]
        best = max(same_repo, key=lambda o: jaccard(tokens[key(o)], tokens[k]), default=None)
        score = jaccard(tokens[key(best)], tokens[k]) if best else 0.0
        milestone = issue.get("milestone") or {}
        due = milestone.get("dueOn")
        idle = now - last_activity(issue)
        if best and score >= JACCARD:
            entry.update(
                cls="likely-duplicate",
                detail=f"title {score:.0%} like {ref(best, scope_repo)} {best['title']}",
                action=f"duplicate:{k[1]}:{best['number']}",
                proposal=f"close as duplicate of {ref(best, scope_repo)}",
            )
        elif past_due(due, now):
            entry.update(
                cls="stale",
                detail=f"milestone '{milestone['title']}' was due {due[:10]}",
                action=f"close:{k[1]}",
                proposal="close, or move to a current milestone",
            )
        elif idle > timedelta(days=STALE_DAYS):
            entry.update(
                cls="stale",
                detail=f"no activity for {idle.days} days",
                action=f"close:{k[1]}",
                proposal="close, or say why it is still open",
            )
        elif k in missing:
            fields = missing[k]
            entry.update(
                cls="missing-fields",
                detail=", ".join(fields),
                action=None,
                proposal="fill " + ", ".join(fields),
            )
        else:
            entry.update(cls="complete", detail="", action=None, proposal=None)
        out.append(entry)
    return out


def overdue_milestones(issues: list[dict], now: datetime) -> list[dict]:
    seen: dict[tuple[str, int], dict] = {}
    for issue in issues:
        m = issue.get("milestone") or {}
        if m and m.get("state") == "OPEN" and past_due(m.get("dueOn"), now):
            entry = seen.setdefault(
                (key(issue)[0], m["number"]),
                {
                    "repo": key(issue)[0],
                    "number": m["number"],
                    "title": m["title"],
                    "due": m["dueOn"][:10],
                    "open_issues": 0,
                },
            )
            entry["open_issues"] += 1
    return sorted(seen.values(), key=lambda m: (m["repo"], m["due"]))


RECONCILE_NOTE = (
    "Lifecycle states that contradict each other (reconcile.py), by invariant. Report-only:"
    " `apply` changes none of them."
)


def render(scope: str, read_at: str, entries: list[dict], milestones: list[dict]) -> str:
    lines = [
        f"# Backlog review: {scope}",
        "",
        f"Read {read_at}; {len(entries)} open issues. Stale means no activity by a person"
        f" for {STALE_DAYS} days, or past the milestone due date. Approve actions by"
        " their `apply` string.",
    ]
    for cls in CLASSES:
        group = [e for e in entries if e["cls"] == cls]
        lines += ["", f"## {cls} ({len(group)})", ""]
        if not group:
            lines.append("None.")
        for e in group:
            line = f"- {e['repo']}#{e['number']} {e['title']}"
            if e["detail"]:
                line += f" - {e['detail']}"
            if e["proposal"]:
                line += f". Proposed: {e['proposal']}"
            if e["action"]:
                line += f" (`apply {e['action']}`)"
            lines.append(line)
    lines += ["", f"## overdue milestones ({len(milestones)})", ""]
    if not milestones:
        lines.append("None.")
    for m in milestones:
        lines.append(
            f"- {m['repo']} milestone '{m['title']}' due {m['due']},"
            f" {m['open_issues']} open issues. Proposed: move the due date or close it"
        )
    return "\n".join(lines) + "\n"


def report(args) -> int:
    now = parse_time(args.now) if args.now else datetime.now(timezone.utc)
    read_at = ih.now_utc()
    try:
        issues = ih.load(args.repo, args.project)
        findings = reconcile.detect(reconcile.load(args.repo, args.project), now)
    except ih.GhError as exc:
        print(f"backlog_review: {exc}", file=sys.stderr)
        return 2
    entries = classify(issues, now, args.repo)
    milestones = overdue_milestones(issues, now)
    scope = args.repo or f"project {args.project}"
    if args.json:
        text = json.dumps(
            {
                "scope": scope,
                "read_at": read_at,
                "now": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "issues": entries,
                "overdue_milestones": milestones,
                "reconcile": {"counts": reconcile.counts(findings), "findings": findings},
            },
            indent=2,
        )
    else:
        text = render(scope, read_at, entries, milestones)
        text += (
            "\n".join(
                ["", f"## reconciliation ({len(findings)})", "", RECONCILE_NOTE]
                + reconcile.render_lines(findings, "###")
            )
            + "\n"
        )
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text if text.endswith("\n") else text + "\n")
    print(text, end="" if text.endswith("\n") else "\n")
    return 0


def apply(args) -> int:
    parsed = []
    for action in args.actions:
        m = ACTION.match(action)
        if not m:
            print(f"backlog_review: unknown action '{action}'", file=sys.stderr)
            return 2
        parsed.append((int(m[1]), int(m[2])) if m[1] else (int(m[3]), None))
    try:
        # Re-read every named issue before changing any, so a refusal changes nothing.
        current = {n: ih.rest(f"repos/{args.repo}/issues/{n}") for p in parsed for n in p if n}
    except ih.GhError as exc:
        print(f"backlog_review: {exc}", file=sys.stderr)
        return 2
    refused = [
        f"#{n} is {current[n]['state']}, not open"
        for n, _ in parsed
        if current[n]["state"] != "open" or "pull_request" in current[n]
    ]
    refused += [f"#{n} cannot duplicate itself" for n, m in parsed if n == m]
    if refused:
        for r in refused:
            print(f"backlog_review: refused: {r}", file=sys.stderr)
        return 1
    try:
        for n, original in parsed:
            if original:
                ih.rest(
                    f"repos/{args.repo}/issues/{n}/comments",
                    "POST",
                    body=f"Duplicate of #{original}",
                )
                ih.rest(
                    f"repos/{args.repo}/issues/{n}",
                    "PATCH",
                    state="closed",
                    state_reason="duplicate",
                )
                print(f"closed #{n} as duplicate of #{original}")
            else:
                ih.rest(
                    f"repos/{args.repo}/issues/{n}",
                    "PATCH",
                    state="closed",
                    state_reason="not_planned",
                )
                print(f"closed #{n} as not planned")
    except ih.GhError as exc:
        print(f"backlog_review: {exc}", file=sys.stderr)
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    rp = sub.add_parser("report", help="classify open issues; changes nothing")
    scope = rp.add_mutually_exclusive_group(required=True)
    scope.add_argument("--repo", help="owner/name")
    scope.add_argument("--project", help="owner/number of a GitHub Project")
    rp.add_argument("--out", help="also write the report to this file")
    rp.add_argument("--json", action="store_true")
    rp.add_argument("--now", help="classify as of this ISO time instead of the clock")
    apl = sub.add_parser("apply", help="apply approved actions")
    apl.add_argument("--repo", required=True)
    apl.add_argument("actions", nargs="+", metavar="ACTION")
    args = ap.parse_args(argv)
    if args.cmd == "report" and args.project and not re.fullmatch(r"[^/\s]+/\d+", args.project):
        ap.error("--project takes owner/number, e.g. stefan-jansen/2")
    return report(args) if args.cmd == "report" else apply(args)


if __name__ == "__main__":
    sys.exit(main())
