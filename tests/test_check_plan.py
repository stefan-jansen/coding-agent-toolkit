"""check_plan.py: old plans still pass; --strict checks every issue-contract field.

Fixtures are plans `decompose` wrote: `old-shape.md` before the issue contract
existed (2 issues, none of the new fields), `complete.md` with every field.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import check_plan
import pytest

SCRIPT = Path(check_plan.__file__)
PLANS = Path(__file__).parent / "fixtures" / "plans"
COMPLETE = (PLANS / "complete.md").read_text()


def run(path: Path, *flags: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *flags, str(path)], capture_output=True, text=True
    )


def drop_line(text: str, line: str, after: str | None = None) -> str:
    """Remove the first occurrence of `line` (as a whole line) after the marker `after`."""
    lines = text.splitlines()
    start = 0 if after is None else lines.index(after)
    idx = lines.index(line, start)
    return "\n".join(lines[:idx] + lines[idx + 1 :]) + "\n"


def test_old_shape_passes_with_one_warning_per_missing_field():
    proc = run(PLANS / "old-shape.md")
    assert proc.returncode == 0
    warnings = [ln for ln in proc.stderr.splitlines() if ln.startswith("check_plan: WARN")]
    # 3 plan-level fields, plus Priority and three sections for each of 2 issues.
    assert len(warnings) == 3 + 2 * 4
    assert sum("'Priority:" in w for w in warnings) == 2


def test_old_shape_fails_strict():
    assert run(PLANS / "old-shape.md", "--strict").returncode == 1


def test_complete_passes_strict_without_warnings():
    proc = run(PLANS / "complete.md", "--strict")
    assert proc.returncode == 0, proc.stderr
    assert "WARN" not in proc.stderr and "FAIL" not in proc.stderr


# Issue 2 of complete.md mentions "`Priority: p0|p1|p2` line" in a bullet, so a
# field regex that matched inside prose would miss the removed Priority line.
REMOVALS = {
    "priority": (
        "Priority: p1",
        "**Issue 2 - Plan format carries due date, assignee, Project and per-issue contract**",
        "'Priority:",
    ),
    "due": ("Due: 2026-11-28", None, "'Due:'"),
    "assignee": ("Assignee: stefan-jansen", None, "'Assignee:'"),
    "project": ("Project: Agent toolkit", None, "'Project:'"),
    "deliverable": ("### Deliverable", "**Issue 1 - Issue hygiene check**", "Deliverable"),
    "acceptance": (
        "### Acceptance criteria",
        "**Issue 5 - backlog-review skill**",
        "Acceptance criteria",
    ),
    "tests": (
        "### Tests",
        "**Issue 4 - PR evidence sections in next-issue and merge checks in ship**",
        "Tests",
    ),
}


@pytest.mark.parametrize("field", REMOVALS)
def test_strict_fails_when_one_field_is_removed(tmp_path, field):
    line, after, named = REMOVALS[field]
    plan = tmp_path / "plan.md"
    plan.write_text(drop_line(COMPLETE, line, after))
    strict = run(plan, "--strict")
    assert strict.returncode == 1
    fails = [ln for ln in strict.stderr.splitlines() if ln.startswith("check_plan: FAIL ")]
    named_lines = [ln for ln in fails if named in ln and "fields missing" not in ln]
    assert len(named_lines) == 1, strict.stderr
    assert run(plan).returncode == 0


def test_priority_in_prose_is_not_a_priority_line(tmp_path):
    """The word inside a sentence does not satisfy the field."""
    text = drop_line(COMPLETE, "Priority: p1", REMOVALS["priority"][1])
    assert "a `Priority: p0|p1|p2` line" in text
    plan = tmp_path / "plan.md"
    plan.write_text(text)
    assert "issue 2: no 'Priority:" in run(plan, "--strict").stderr


def test_shape_errors_still_fail_without_strict(tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_text(COMPLETE.replace("**Issue 3 -", "**Issue 4 -", 1))
    proc = run(plan)
    assert proc.returncode == 1
    assert "expected 1..6 with no gaps" in proc.stderr


def test_parse_reads_plan_fields_and_priorities():
    plan = check_plan.parse(COMPLETE.splitlines())
    assert plan["fields"] == {
        "Due": "2026-11-28",
        "Assignee": "stefan-jansen",
        "Project": "Agent toolkit",
    }
    assert [i["priority"] for i in plan["issues"]] == ["p1", "p1", "p1", "p1", "p1", "p2"]


def test_due_line_inside_an_issue_is_not_the_plan_due_date(tmp_path):
    """Plan-level fields count only before the milestone heading."""
    text = drop_line(COMPLETE, "Due: 2026-11-28")
    text = text.replace("Priority: p2\n", "Priority: p2\n\nDue: 2027-01-31\n", 1)
    plan = tmp_path / "plan.md"
    plan.write_text(text)
    proc = run(plan, "--strict")
    assert proc.returncode == 1
    assert "plan: no 'Due:' line" in proc.stderr
