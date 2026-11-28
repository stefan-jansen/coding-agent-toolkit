#!/usr/bin/env python3
"""Validate that a plan.md is in the shape /plan-issues parses.

    check_plan.py [--strict] <path/to/plan.md>

Exits 1 and names the offending line on a shape violation. The issue-contract
fields (plan-level `Due:`, `Assignee:`, `Project:`; per issue `Priority:` and
the `Deliverable`, `Acceptance criteria` and `Tests` sections) print one
warning each when missing and leave the exit code at 0, so a plan written
before the contract still materialises; `--strict` makes them fail too.

The parse rules here and the ones documented in plan-issues/SKILL.md are the
same rules; change both together. plan-issues/materialize.py imports `parse`.
"""

from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

MILESTONE = re.compile(r"^###\s+Milestone:\s*`(.+?)`\s*$")
# Separator: plain dash (preferred), double dash, or em dash.
ISSUE = re.compile(r"^\*\*Issue\s+(\d+)\s+(?:-|--|—)\s+(.+?)\*\*\s*$")
SECTION = re.compile(r"^##\s+\S")

# Contract fields. Each is a whole line, so the same word inside prose never counts.
PLAN_FIELDS = {
    "Due": re.compile(r"^Due:\s*(\S.*?)\s*$"),
    "Assignee": re.compile(r"^Assignee:\s*@?(\S.*?)\s*$"),
    "Project": re.compile(r"^Project:\s*(\S.*?)\s*$"),
}
PRIORITY = re.compile(r"^Priority:\s*(\S+)\s*$")
ISSUE_SECTIONS = ("Deliverable", "Acceptance criteria", "Tests")
LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


def _section_heading(name: str) -> re.Pattern:
    # `###`-or-deeper heading, or a bold-only line; `## ` would end the issue body.
    return re.compile(rf"^(?:#{{3,6}}\s+{re.escape(name)}|\*\*{re.escape(name)}:?\*\*):?\s*$", re.I)


SECTION_HEADINGS = {name: _section_heading(name) for name in ISSUE_SECTIONS}


def parse(lines: list[str]) -> dict:
    """Milestone, plan-level fields and issues (number, title, body lines, line number)."""
    milestones = [(i + 1, m.group(1)) for i, ln in enumerate(lines) if (m := MILESTONE.match(ln))]
    m_line = milestones[0][0] if milestones else len(lines) + 1
    fields: dict[str, str] = {}
    for ln in lines[: m_line - 1]:
        for name, rx in PLAN_FIELDS.items():
            if name not in fields and (m := rx.match(ln)):
                fields[name] = m.group(1)
    heads = [
        (i + 1, int(m.group(1)), m.group(2)) for i, ln in enumerate(lines) if (m := ISSUE.match(ln))
    ]
    issues = []
    for idx, (ln, num, title) in enumerate(heads):
        end = heads[idx + 1][0] - 1 if idx + 1 < len(heads) else len(lines)
        body = []
        for line in lines[ln:end]:
            if SECTION.match(line):
                break
            body.append(line)
        while body and not body[0].strip():
            body.pop(0)
        while body and not body[-1].strip():
            body.pop()
        prio = next((m.group(1) for b in body if (m := PRIORITY.match(b))), None)
        issues.append({"line": ln, "number": num, "title": title, "body": body, "priority": prio})
    return {"milestones": milestones, "fields": fields, "issues": issues}


def check(lines: list[str]) -> list[str]:
    errors: list[str] = []

    milestones = [(i + 1, m.group(1)) for i, ln in enumerate(lines) if (m := MILESTONE.match(ln))]
    if not milestones:
        near = [i + 1 for i, ln in enumerate(lines) if ln.lstrip().startswith("### Milestone")]
        where = f" (closest: line {near[0]})" if near else ""
        errors.append(f"no '### Milestone: `<version> - <title>`' heading found{where}")
    elif len(milestones) > 1:
        where = ", ".join(f"line {n}" for n, _ in milestones)
        errors.append(f"{len(milestones)} milestone headings, expected exactly 1 ({where})")

    issues = [
        (i + 1, int(m.group(1)), m.group(2)) for i, ln in enumerate(lines) if (m := ISSUE.match(ln))
    ]
    if not issues:
        errors.append("no '**Issue N - <title>**' headings found")
        near = [i + 1 for i, ln in enumerate(lines) if ln.lstrip().startswith("**Issue")]
        if near:
            errors.append(f"  lines starting with '**Issue' that did not parse: {near}")
        return errors

    numbers = [n for _, n, _ in issues]
    if numbers != list(range(1, len(numbers) + 1)):
        first_bad = next(
            (
                ln
                for (ln, n, _), want in zip(issues, range(1, len(numbers) + 1), strict=True)
                if n != want
            ),
            issues[0][0],
        )
        errors.append(
            f"line {first_bad}: issue numbers are {numbers}, "
            f"expected 1..{len(numbers)} with no gaps"
        )

    if milestones:
        m_line = milestones[0][0]
        early = [ln for ln, _, _ in issues if ln < m_line]
        if early:
            errors.append(f"issue heading(s) before the milestone heading at line(s) {early}")

    # Every issue needs a non-empty body, and no '## ' section may sit between two issues.
    starts = [ln for ln, _, _ in issues]
    for idx, (ln, num, title) in enumerate(issues):
        end = starts[idx + 1] - 1 if idx + 1 < len(starts) else len(lines)
        body = [x for x in lines[ln:end] if x.strip()]
        if not body:
            errors.append(f"line {ln}: issue {num} ('{title}') has an empty body")
        if idx + 1 < len(starts):
            interrupting = [ln + 1 + j for j, x in enumerate(lines[ln:end]) if SECTION.match(x)]
            if interrupting:
                errors.append(
                    f"line {interrupting[0]}: '## ' section between issue {num} and issue "
                    f"{num + 1}; plan-issues would truncate the body there"
                )
    return errors


def contract_warnings(lines: list[str]) -> list[str]:
    """One message per missing or malformed issue-contract field."""
    plan = parse(lines)
    out: list[str] = []
    fields = plan["fields"]
    for name in PLAN_FIELDS:
        if name not in fields:
            out.append(f"plan: no '{name}:' line before the milestone heading")
    if "Due" in fields:
        try:
            date.fromisoformat(fields["Due"])
        except ValueError:
            out.append(f"plan: 'Due: {fields['Due']}' is not a YYYY-MM-DD date")
    if "Assignee" in fields and not LOGIN.match(fields["Assignee"]):
        out.append(f"plan: 'Assignee: {fields['Assignee']}' is not a GitHub login")
    for issue in plan["issues"]:
        where = f"line {issue['line']}: issue {issue['number']}"
        if issue["priority"] is None:
            out.append(f"{where}: no 'Priority: p0|p1|p2' line")
        elif issue["priority"].lower() not in ("p0", "p1", "p2"):
            out.append(f"{where}: 'Priority: {issue['priority']}' is not p0, p1 or p2")
        for name, rx in SECTION_HEADINGS.items():
            if not any(rx.match(b) for b in issue["body"]):
                out.append(f"{where}: no '### {name}' section")
    return out


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    strict = "--strict" in args
    args = [a for a in args if a != "--strict"]
    if len(args) != 1:
        print("usage: check_plan.py [--strict] <path/to/plan.md>", file=sys.stderr)
        return 2
    path = Path(args[0])
    if not path.is_file():
        print(f"check_plan: no such file: {path}", file=sys.stderr)
        return 2
    try:
        lines = path.read_text().splitlines()
    except OSError as exc:
        print(f"check_plan: cannot read {path}: {exc}", file=sys.stderr)
        return 2

    errors = check(lines)
    if errors:
        print(f"check_plan: FAIL {path}", file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        return 1

    warnings = contract_warnings(lines)
    label = "FAIL" if strict else "WARN"
    for w in warnings:
        print(f"check_plan: {label} {w}", file=sys.stderr)
    if strict and warnings:
        print(
            f"check_plan: FAIL {path}: {len(warnings)} issue-contract fields missing",
            file=sys.stderr,
        )
        return 1

    plan = parse(lines)
    print(f"check_plan: OK {path}")
    print(f"  milestone: {plan['milestones'][0][1]}")
    print(f"  issues:    {len(plan['issues'])}")
    if warnings:
        print(f"  contract:  {len(warnings)} fields missing (see warnings; --strict fails on them)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
