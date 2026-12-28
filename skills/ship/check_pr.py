#!/usr/bin/env python3
"""The ship gate: refuse a PR whose evidence is incomplete.

    check_pr.py --repo owner/name --pr N [--json]

Refuses, naming each missing item, when the PR body lacks a non-empty Reuse,
Performance or Tests section, or when its Tests section leaves out a test or
command that an issue it closes names, or when a check the base branch
requires is not green. Checks the branch does not require are not gated.
A section counts under a heading of any
level, a bold line, or a <details><summary> block. The issues a PR closes are
the `close/fix/resolve #N` keywords in its body and commit messages, also for an
issue of another repository (`Closes owner/repo#N`); one that cannot be read refuses
the merge (exit 2). An issue
names a test or command by starting a bullet of its Tests section with it in
backticks, as in `- `tests/test_x.py::test_y`: fails when ...`; the PR's Tests
section must contain it, or for a pytest id the test's name.

Exit status: 0 the PR may merge, 1 refused, 2 gh or usage error.
Stdlib plus `gh`, REST only; reuses ../backlog-review/issue_hygiene.py.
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

NAMED = re.compile(r"^\s*[-*]\s+`([^`\n]+)`", re.M)


def keyword_refs(text: str, repo: str) -> set[tuple[str, int]]:
    """(repository, number) of each issue a closing keyword in `text` names.

    The repository is lower case, since GitHub ignores case in names; `repo` is the one
    a reference without a repository means.
    """
    return {((other or repo).lower(), int(num)) for other, num in KEYWORD.findall(text or "")}


def closing_refs(pr: dict, repo: str) -> set[tuple[str, int]]:
    refs = keyword_refs(pr["body"], repo)
    for message in pr["commits"]:
        refs |= keyword_refs(message, repo)
    return refs


def missing_sections(body: str) -> list[str]:
    return [name for name in SECTIONS if not ih.has_content(ih.section(body, name))]


def named_evidence(issue_body: str | None) -> list[str]:
    """The tests and commands an issue names, in order: in `Acceptance criteria and tests`, or
    in the `Tests` section of an issue written before those two were one."""
    named = ih.section(issue_body, "Acceptance criteria and tests")
    return NAMED.findall(named or ih.section(issue_body, "Tests") or "")


def mentioned(item: str, text: str) -> bool:
    return item in text or ("::" in item and item.rsplit("::", 1)[1] in text)


PASSED = ("success", "neutral", "skipped")


def check_problems(checks: dict | None, required: set[str] | None = None) -> list[str]:
    """One message per check run or commit status on the head that is not green.

    A run still queued or in progress is not green. No checks at all passes.

    `required` names the base branch's required status checks, when it has them
    and they are readable. Given those, they are the ones gated, and one that has
    not reported at all is itself a problem. Gating every check instead refuses
    merges the branch would accept: where a matrix outruns the runners it asks
    for, a job that never gets scheduled lands as `cancelled`, and a repo that
    does not require that job merges while this gate would not. Without a
    readable list every check is gated, since nothing else says which ones the
    branch treats as load-bearing.
    """
    checks = checks or {}
    problems = []
    reported = set()
    for run in checks.get("check_runs", []):
        name = run["name"]
        if required is not None and name not in required:
            continue
        reported.add(name)
        if run["status"] != "completed":
            problems.append(f"check '{name}' is {run['status']}")
        elif run["conclusion"] not in PASSED:
            problems.append(f"check '{name}' concluded {run['conclusion']}")
    for status in checks.get("statuses", []):
        context = status["context"]
        if required is not None and context not in required:
            continue
        reported.add(context)
        if status["state"] != "success":
            problems.append(f"status '{context}' is {status['state']}")
    missing = sorted((required or set()) - reported)
    problems += [f"required check '{name}' has not reported" for name in missing]
    return problems


def fetch_required_contexts(repo: str, branch: str) -> set[str] | None:
    """The branch's required status checks, or None when it has none or they are
    not readable: the protection endpoint needs admin and 404s without it."""
    try:
        protection = ih.rest(f"repos/{repo}/branches/{branch}/protection")
    except ih.GhError:
        return None
    contexts = ((protection or {}).get("required_status_checks") or {}).get("contexts") or []
    return set(contexts) or None


def fetch_checks(repo: str, sha: str) -> dict:
    """The check runs and the latest commit status per context on `sha`."""
    out = ih.gh(
        "api",
        "--paginate",
        f"repos/{repo}/commits/{sha}/check-runs?per_page=100",
        "--jq",
        ".check_runs[]",
    )
    runs = [json.loads(line) for line in out.splitlines() if line.strip()]
    statuses = ih.rest(f"repos/{repo}/commits/{sha}/status?per_page=100")["statuses"]
    return {"check_runs": runs, "statuses": statuses}


def gate(pr: dict, issues: list[dict]) -> list[str]:
    """One message per reason the PR must not merge; `issues` are the ones it closes."""
    problems = [
        f"PR body has no non-empty '{name}' section" for name in missing_sections(pr["body"])
    ]
    problems += check_problems(pr.get("checks"), pr.get("required"))
    tests = ih.section(pr["body"], "Tests") or ""
    for issue in sorted(issues, key=lambda i: i["number"]):
        for item in named_evidence(issue.get("body")):
            if not mentioned(item, tests):
                ref = issue.get("ref") or f"#{issue['number']}"
                problems.append(f"PR Tests section does not name `{item}` from issue {ref}")
    return problems


def fetch(repo: str, number: int) -> tuple[dict, list[dict]]:
    """The PR (title, body, commit messages, head checks) and the issues it closes."""
    raw = ih.rest(f"repos/{repo}/pulls/{number}")
    commits = ih.rest_list(f"repos/{repo}/pulls/{number}/commits")
    pr = {
        "number": number,
        "title": raw["title"],
        "body": raw["body"] or "",
        "milestone": raw["milestone"],
        "head_sha": raw["head"]["sha"],
        "commits": [c["commit"]["message"] for c in commits],
        "checks": fetch_checks(repo, raw["head"]["sha"]),
        "required": fetch_required_contexts(repo, raw["base"]["ref"]),
    }
    issues = []
    for home, n in sorted(closing_refs(pr, repo)):
        ref = f"#{n}" if home == repo.lower() else f"{home}#{n}"
        issues.append({**ih.rest(f"repos/{home}/issues/{n}"), "ref": ref})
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
    problems = gate(pr, issues)
    if args.json:
        print(
            json.dumps(
                {
                    "repo": args.repo,
                    "pr": args.pr,
                    "milestone": (pr["milestone"] or {}).get("title"),
                    "closes": [i["ref"] for i in issues],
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
