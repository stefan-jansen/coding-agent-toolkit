#!/usr/bin/env python3
"""Validate that a plan.md is in the shape /plan-issues parses.

    check_plan.py [--strict] <path/to/plan.md>
    check_plan.py [--strict] --spec <path/to/spec.md> <path/to/plan.md> [<another plan.md> ...]

A plan with exactly one issue may omit the milestone heading; plan-issues then
creates the issue alone. Exits 1 and names the offending line on a shape
violation, including a
`Blocked by:` line that names a missing issue, the issue itself, or a cycle, and
a `Key:` that is not a slug or that two issues share. The issue-contract
fields (plan-level `Due:`; per issue `Key:`, `Priority:`, the sections of its
form, a test or command that shows the result, and the `Inspect:`, `Risk:` and
`Size:` lines of `Review evidence`; a `Size:` above 600 lines needs a reason)
print one warning each when missing and leave the exit code at 0, so a plan
written before the contract still materialises; `--strict` makes them fail too.
An issue with the line `Kind: research` has the research form. One written before
the present form, with `What happens today` or `Why change it this way?`, is checked
against the form it was written in.
`Project:` is optional: a plan without one adds its issues to no GitHub Project.

A plan also needs a settled review beside it, as `review_plan.py` writes it: `review.md` for
`plan.md`, and `<name>.review.md` for a plan `<name>.md` of another name. The review has the state
`done` and the number of its findings. A `## Plan review` section of the plan answers each finding
by its number, `3. <finding>: changed. <what>` or `3. <finding>: not changed. <reason>`.
What is missing there is reported in the same way, as a warning or, with `--strict`, a failure.

The parse rules here and the ones documented in plan-issues/SKILL.md are the
same rules; change both together. plan-issues/materialize.py imports `parse`.

With `--spec`, it also fails when the spec has no Verification row for one of
its acceptance criteria, when a criterion is named by no issue's `Covers:`
line, or when a `Covers:` line names a criterion the spec does not have. When
the work unit holds `prompts/*.md`, the user's messages as `save_prompt.py`
stored them, the spec's `## Requests` section must name each file, followed by a
table row for each request with its outcome.

A spec whose work spans repositories has one plan for each. Pass them all: each is checked as
above, and a criterion fails only when no issue of any of them covers it.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable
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
TITLE_CHARS = 60  # longer ones are cut in lists of issues

# `Key: borrow-rate-model` identifies the issue for good; its title and number may change.
KEY = re.compile(r"^Key:\s*(\S.*?)\s*$")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
# `Covers: 1, 3` names spec acceptance criteria; `Blocked by: Issue 2, Issue 4` plan issues.
COVERS = re.compile(r"^Covers:\s*(.*?)\s*$")
BLOCKED_BY = re.compile(r"^Blocked by:\s*(.*?)\s*$")
SPEC_CRITERION = re.compile(r"^(\d+)\.\s")
VERIFICATION_ROW = re.compile(r"^\|\s*(\d+)\s*\|")
ISSUE_SECTIONS = (
    "Purpose",
    "Deliverable",
    "Context",
    "Scope",
    "Acceptance criteria and tests",
    "Decisions requiring approval",
    "Review evidence",
)
RESEARCH_SECTIONS = (
    "Question",
    "Decision",
    "Context",
    "Expected result",
    "Method",
    *ISSUE_SECTIONS[3:],
)
EARLIER_SECTIONS = (
    "What happens today",
    "Why change it this way?",
    "Deliverable",
    "Acceptance criteria",
    "Tests",
    "Review",
)
KIND = re.compile(r"^Kind:\s*(\S+)\s*$")
# A bullet that starts with a test id or command in backticks, below its criterion or alone.
NAMED = re.compile(r"^\s*[-*]\s+`([^`\n]+)`", re.M)


def _review_line(word: str) -> re.Pattern:
    return re.compile(rf"^(?:[-*+]\s+)?\**{word}(?:\**:|:\**)\s*[^\s*]", re.I)


# What the reviewer inspects, one line each in the section that says so.
REVIEW_LINES = {name: _review_line(name) for name in ("Inspect", "Risk", "Size")}
EARLIER_REVIEW_LINES = {
    name: _review_line(word)
    for name, word in (
        ("Behaviour", "behaviou?r"),
        ("Files", "files"),
        ("Risk", "risk"),
        ("Size", "size"),
    )
}
MAX_LINES = 600  # added production code of one issue; more needs `one issue because <reason>`
# `250`, `about 1,200 lines` or `200-400; one issue because ...`; not `1.2k` or `3 files`.
ESTIMATE = re.compile(
    r"^[-*+\s]*size[*:\s]*(?:about\s+|~\s*)?(\d[\d,]*)(?:\s*(?:-|to)\s*(\d[\d,]*))?"
    r"\s*(?:lines(?: of(?: production)? code)?\s*)?(?:[;(]|$)",
    re.I,
)
ONE_ISSUE = re.compile(r"\bone issue because\b(?!\s*<).*\w", re.I)
LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


def _section_heading(name: str) -> re.Pattern:
    # `###`-or-deeper heading, or a bold-only line; `## ` would end the issue body.
    return re.compile(rf"^(?:#{{3,6}}\s+{re.escape(name)}|\*\*{re.escape(name)}:?\*\*):?\s*$", re.I)


SECTION_HEADINGS = {
    name: _section_heading(name)
    for name in (*ISSUE_SECTIONS, *RESEARCH_SECTIONS, *EARLIER_SECTIONS)
}
# A section ends at the next `###`-or-deeper heading or a bold line naming another issue
# section; other bold lines are labels inside it. Issue field lines (`Closes:`, `Premises:`)
# may sit in a section but are not its content.
ANY_HEADING = re.compile(r"^#{3,6}\s+\S")
FIELD_LINE = re.compile(
    r"^(?:Closes|Advances|Priority|Covers|Blocked by|Premises|Simulates trading|Key|Kind):", re.I
)
COMMENT = re.compile(r"<!--.*?-->", re.S)
PLACEHOLDERS = {"todo", "tbd", "-", "n/a", "..."}
LIST_MARKER = re.compile(r"^(?:[-*+]|\d+\.)\s+")


def section_lines(body: list[str], heading: re.Pattern) -> list[str] | None:
    """The lines under the first heading matching `heading`; None when there is none."""
    for i, line in enumerate(body):
        if heading.match(line):
            out = []
            for rest in body[i + 1 :]:
                if ANY_HEADING.match(rest) or any(h.match(rest) for h in SECTION_HEADINGS.values()):
                    break
                if not FIELD_LINE.match(rest):
                    out.append(rest)
            return out
    return None


def is_empty(lines: list[str]) -> bool:
    """True when no line holds more than blanks, comments or a placeholder (TODO, TBD, -, n/a,
    ...), whole line, case-insensitive, with or without a list marker."""
    for line in COMMENT.sub("", "\n".join(lines)).splitlines():
        text = line.strip().lower()
        if text and text not in PLACEHOLDERS and LIST_MARKER.sub("", text) not in PLACEHOLDERS:
            return False
    return True


def _numbers(body: list[str], rx: re.Pattern) -> list[int]:
    return [int(n) for b in body if (m := rx.match(b)) for n in re.findall(r"\d+", m.group(1))]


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
        key = next((m.group(1) for b in body if (m := KEY.match(b))), None)
        issues.append(
            {
                "line": ln,
                "number": num,
                "title": title,
                "body": body,
                "key": key,
                "priority": prio,
                "covers": _numbers(body, COVERS),
                "blocked_by": _numbers(body, BLOCKED_BY),
            }
        )
    return {"milestones": milestones, "fields": fields, "issues": issues}


def check(lines: list[str]) -> list[str]:
    errors: list[str] = []

    milestones = [(i + 1, m.group(1)) for i, ln in enumerate(lines) if (m := MILESTONE.match(ln))]
    single = len([ln for ln in lines if ISSUE.match(ln)]) == 1
    if not milestones and not single:  # a one-issue plan needs no milestone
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
            (ln for want, (ln, n, _) in enumerate(issues, 1) if n != want),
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
    parsed = parse(lines)["issues"]
    return errors + key_errors(parsed) + dependency_errors(parsed)


def key_errors(issues: list[dict]) -> list[str]:
    """A `Key:` must be a slug and belong to one issue; a missing one is a contract warning."""
    errors = []
    owner: dict[str, int] = {}
    for i in issues:
        key = i["key"]
        if key is None:
            continue
        where = f"line {i['line']}: issue {i['number']}"
        if not SLUG.fullmatch(key):
            errors.append(f"{where}: 'Key: {key}' is not a slug (a-z, 0-9, single dashes)")
        elif key in owner:
            errors.append(f"{where}: key '{key}' is already the key of issue {owner[key]}")
        else:
            owner[key] = i["number"]
    return errors


def dependency_errors(issues: list[dict]) -> list[str]:
    """`Blocked by:` must name other issues of this plan and form no cycle."""
    known = {i["number"] for i in issues}
    errors = []
    for i in issues:
        for b in i["blocked_by"]:
            if b == i["number"]:
                errors.append(f"line {i['line']}: issue {b} is blocked by itself")
            elif b not in known:
                errors.append(
                    f"line {i['line']}: issue {i['number']} is blocked by issue {b}, "
                    "which the plan does not have"
                )
    graph = {
        i["number"]: [b for b in i["blocked_by"] if b in known and b != i["number"]] for i in issues
    }
    state: dict[int, int] = {}  # 1 on the current path, 2 finished

    def visit(n: int, path: list[int]) -> list[int] | None:
        state[n] = 1
        for b in graph[n]:
            if state.get(b) == 1:
                return path[path.index(b) :] + [b]
            if b not in state and (cycle := visit(b, path + [b])):
                return cycle
        state[n] = 2
        return None

    for n in graph:
        if n not in state and (cycle := visit(n, [n])):
            errors.append("Blocked by cycle: " + " -> ".join(f"issue {c}" for c in cycle))
            break
    return errors


def _spec_section(lines: list[str], heading: str) -> list[str] | None:
    rx = re.compile(rf"^##\s+{re.escape(heading)}\s*$", re.I)
    start = next((i for i, ln in enumerate(lines) if rx.match(ln)), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if SECTION.match(lines[i])), len(lines))
    return lines[start + 1 : end]


def coverage_errors(plans: dict[Path, dict], spec_lines: list[str]) -> list[str]:
    """Every spec criterion has a Verification row and an issue in one of the plans covering it."""
    criteria_lines = _spec_section(spec_lines, "Acceptance criteria")
    if criteria_lines is None:
        return ["spec: no '## Acceptance criteria' section"]
    criteria = [int(m.group(1)) for ln in criteria_lines if (m := SPEC_CRITERION.match(ln))]
    if not criteria:
        return ["spec: no numbered acceptance criteria ('1. ...')"]
    errors = []
    rows = _spec_section(spec_lines, "Verification")
    if rows is None:
        errors.append("spec: no '## Verification' section (check, evidence, failure per criterion)")
    else:
        verified = {int(m.group(1)) for ln in rows if (m := VERIFICATION_ROW.match(ln))}
        errors += [
            f"spec: criterion {c} has no Verification row" for c in criteria if c not in verified
        ]
    issues = [(path, i) for path, plan in plans.items() for i in plan["issues"]]
    covered = {c for _, i in issues for c in i["covers"]}
    errors += [
        f"spec: criterion {c} is covered by no issue of {_names(plans)} "
        "(add it to a 'Covers:' line, or pass the other plan that covers it)"
        for c in criteria
        if c not in covered
    ]
    return errors + [
        f"{path} line {i['line']}: issue {i['number']} covers criterion {c}, "
        "which the spec does not have"
        for path, i in issues
        for c in i["covers"]
        if c not in criteria
    ]


def _names(paths: Iterable[Path]) -> str:
    return ", ".join(map(str, paths))


REQUEST_ROW = re.compile(r"^\|(.+)\|([^|]*)\|\s*$")
RULE_ROW = re.compile(r"^\|[\s:|-]+\|\s*$")
NAMED_CRITERIA = re.compile(r"\bcriteri(?:on|a)\s+(\d+(?:(?:\s*,\s*|\s+and\s+)\d+)*)", re.I)


def request_errors(spec_lines: list[str], prompts: list[str]) -> list[str]:
    """Every stored prompt is named in the spec's Requests, with an outcome for each request."""
    if not prompts:
        return []
    section = _spec_section(spec_lines, "Requests")
    if section is None:
        return [f"spec: no '## Requests' section, but prompts/ holds {', '.join(prompts)}"]
    criteria = {
        int(m.group(1))
        for ln in _spec_section(spec_lines, "Acceptance criteria") or []
        if (m := SPEC_CRITERION.match(ln))
    }
    rows = dict.fromkeys(prompts, 0)
    errors, current, previous = [], [], ""
    for line in section:
        if named := [name for name in prompts if name in line]:
            current = named
        if RULE_ROW.match(line):  # the line above it was the table's header
            if REQUEST_ROW.match(previous):
                rows.update({name: rows[name] - 1 for name in current})
        elif row := REQUEST_ROW.match(line):
            rows.update({name: rows[name] + 1 for name in current})
            request, outcome = (cell.strip() for cell in row.groups())
            if not outcome:
                errors.append(f"spec: request '{request}' has no outcome")
            for listed in NAMED_CRITERIA.findall(outcome):
                errors += [
                    f"spec: request '{request}' names criterion {n}, which the spec does not have"
                    for n in map(int, re.findall(r"\d+", listed))
                    if n not in criteria
                ]
        previous = line
    return errors + [
        f"spec: '## Requests' lists no request of prompts/{name}"
        for name, count in rows.items()
        if count < 1
    ]


def size_problem(line: str) -> str | None:
    """What is wrong with the `Size:` line of a Review section."""
    estimate = ESTIMATE.match(line)
    if not estimate:
        return "does not start with a number of lines, such as 'Size: 250' or 'Size: 200-400'"
    most = max(int(n.replace(",", "")) for n in estimate.groups() if n)
    if most > MAX_LINES and not ONE_ISSUE.search(line):
        return (
            f"is {most}, more than {MAX_LINES}: split the issue, "
            "or add 'one issue because <reason>'"
        )
    return None


def form(body: list[str]) -> tuple[str, ...]:
    """The sections an issue must have: research, implementation, or the earlier form."""
    if any((m := KIND.match(line)) and m.group(1).lower() == "research" for line in body):
        return RESEARCH_SECTIONS
    earlier = [SECTION_HEADINGS[name] for name in EARLIER_SECTIONS[:2]]
    if any(rx.match(line) for line in body for rx in earlier):
        return EARLIER_SECTIONS
    return ISSUE_SECTIONS


def section_problems(name: str, lines: list[str] | None) -> list[str]:
    """What is wrong with one section of an issue."""
    if lines is None:
        return [f"no '### {name}' section"]
    if is_empty(lines):
        return [f"'### {name}' section is empty or only a placeholder"]
    if name == "Acceptance criteria and tests" and not NAMED.search("\n".join(lines)):
        return [f"'### {name}' names no test or command (a bullet that starts with it in `...`)"]
    wanted = {"Review evidence": REVIEW_LINES, "Review": EARLIER_REVIEW_LINES}.get(name, {})
    out = []
    for item, rx in wanted.items():
        found = next((ln.strip() for ln in lines if rx.match(ln.strip())), None)
        if found is None:
            out.append(f"'### {name}' has no '{item}:' line")
        elif item == "Size" and (problem := size_problem(found)):
            out.append(f"'Size:' {problem}")
    return out


def contract_warnings(lines: list[str]) -> list[str]:
    """One message per missing or malformed issue-contract field."""
    plan = parse(lines)
    out: list[str] = []
    fields = plan["fields"]
    for name in PLAN_FIELDS:
        if name not in fields and name not in ("Project", "Assignee"):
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
        if len(issue["title"]) > TITLE_CHARS:
            length = len(issue["title"])
            out.append(f"{where}: the title has {length} characters, more than {TITLE_CHARS}")
        if issue["key"] is None:
            out.append(f"{where}: no 'Key: <slug>' line")
        if issue["priority"] is None:
            out.append(f"{where}: no 'Priority: p0|p1|p2' line")
        elif issue["priority"].lower() not in ("p0", "p1", "p2"):
            out.append(f"{where}: 'Priority: {issue['priority']}' is not p0, p1 or p2")
        for name in form(issue["body"]):
            found = section_lines(issue["body"], SECTION_HEADINGS[name])
            out += [f"{where}: {problem}" for problem in section_problems(name, found)]
    return out


REVIEW_HEADER = re.compile(r"<!-- plan-review: (\w+), job (\w+), texts (\w+),")
FINDINGS = re.compile(r"^[^\w\n]*Findings:[^\w\n]*(\d+)[^\w\n]*$", re.M)
# An answered finding: `3. <finding>: changed. <what>` or `3. <finding>: not changed. <reason>`.
ANSWER = re.compile(r"^(\d+)\.\s.*?:\W*(?:not\s+)?changed\b\W*\w", re.S | re.I)


def review_path(plan: Path) -> Path:
    """The review of this plan; several plans of one spec may lie in the same folder."""
    return plan.with_name("review.md" if plan.name == "plan.md" else f"{plan.stem}.review.md")


def review_state(review: str) -> tuple[str, str, str] | None:
    """(running, failed or done; the job; the hash of the texts) from the head of a review."""
    head = REVIEW_HEADER.match(review)
    return head.groups() if head else None


def finding_count(review: str) -> int | None:
    """The number the reviewer closed with; None when the answer is empty or was cut short."""
    counts = FINDINGS.findall(review)
    return int(counts[-1]) if counts else None


def review_problems(lines: list[str], path: Path) -> list[str]:
    """What keeps the plan from counting as reviewed in `path`, with every finding settled."""
    section = _spec_section(lines, "Plan review")
    if section is None:
        return ["plan: no '## Plan review' section; have the plan reviewed (review_plan.py)"]
    review = path.read_text(encoding="utf-8") if path.is_file() else ""
    state = review_state(review)
    if state is None:
        return [f"plan: no {path.name} beside it that review_plan.py wrote"]
    if state[0] != "done":
        return [f"plan: the review in {path.name} is '{state[0]}', not 'done'; run review_plan.py"]
    count = finding_count(review)
    if count is None:
        return [f"plan: {path.name} has no 'Findings: <number>' line; it is empty or cut short"]
    # Answers stand before the first heading or issue; those to an earlier round follow a heading.
    ends = (i for i, ln in enumerate(section) if ANY_HEADING.match(ln) or ISSUE.match(ln))
    answers = "\n".join(section[: next(ends, None)])
    items = re.split(r"^(?=\d+\.\s)", answers, flags=re.M)
    answered = {int(m.group(1)) for item in items if (m := ANSWER.match(item))}
    return [
        f"plan: finding {n} of {path.name} has no answer (': changed. <what>' or"
        " ': not changed. <reason>') under '## Plan review'"
        for n in range(1, count + 1)
        if n not in answered
    ]


def print_failure(subject: str, errors: list[str]) -> None:
    print(f"check_plan: FAIL {subject}", file=sys.stderr)
    for e in errors:
        print(f"  {e}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    strict = "--strict" in args
    args = [a for a in args if a != "--strict"]
    spec = None
    if "--spec" in args:
        at = args.index("--spec")
        spec = Path(args[at + 1]) if at + 1 < len(args) else None
        args = args[:at] + args[at + 2 :]
        if spec is None or not spec.is_file():
            print(f"check_plan: no such spec: {spec}", file=sys.stderr)
            return 2
    if not args or (len(args) > 1 and spec is None):
        print(
            "usage: check_plan.py [--strict] [--spec <spec.md>] <path/to/plan.md>\n"
            "       several plans need the --spec that they cover together",
            file=sys.stderr,
        )
        return 2
    texts: dict[Path, list[str]] = {}
    for path in map(Path, args):
        if not path.is_file():
            print(f"check_plan: no such file: {path}", file=sys.stderr)
            return 2
        try:
            texts[path] = path.read_text().splitlines()
        except OSError as exc:
            print(f"check_plan: cannot read {path}: {exc}", file=sys.stderr)
            return 2

    failed = False
    for path, lines in texts.items():
        if errors := check(lines):
            print_failure(str(path), errors)
            failed = True
    if failed:
        return 1
    plans = {path: parse(lines) for path, lines in texts.items()}
    if spec is not None:
        spec_lines = spec.read_text().splitlines()
        prompts = sorted(p.name for p in spec.parent.glob("prompts/*.md"))
        errors = request_errors(spec_lines, prompts) + coverage_errors(plans, spec_lines)
        if errors:
            print_failure(_names(plans), errors)
            return 1

    label = "FAIL" if strict else "WARN"
    missing = {}
    for path, lines in texts.items():
        warnings = contract_warnings(lines) + review_problems(lines, review_path(path))
        missing[path] = len(warnings)
        where = f"{path}: " if len(texts) > 1 else ""
        for w in warnings:
            print(f"check_plan: {label} {where}{w}", file=sys.stderr)
        if strict and warnings:
            print(
                f"check_plan: FAIL {path}: {len(warnings)} issue-contract fields missing",
                file=sys.stderr,
            )
    if strict and any(missing.values()):
        return 1

    for path, plan in plans.items():
        print(f"check_plan: OK {path}")
        ms = plan["milestones"][0][1] if plan["milestones"] else "none (one-issue plan)"
        print(f"  milestone: {ms}")
        print(f"  issues:    {len(plan['issues'])}")
        if missing[path]:
            print(
                f"  contract:  {missing[path]} fields missing "
                "(see warnings; --strict fails on them)"
            )
    if spec is not None:
        print(f"  coverage:  every acceptance criterion in {spec} has a covering issue")
    return 0


if __name__ == "__main__":
    sys.exit(main())
