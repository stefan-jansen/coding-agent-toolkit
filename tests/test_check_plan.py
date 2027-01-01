"""check_plan.py: old plans still pass; --strict checks every issue-contract field.

Fixtures are plans `decompose` wrote: `old-shape.md` before the issue contract
existed (2 issues, none of the new fields), `complete.md` with every field.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import check_plan
import pytest

SCRIPT = Path(check_plan.__file__)
PLANS = Path(__file__).parent / "fixtures" / "plans"
COMPLETE = (PLANS / "complete.md").read_text()


def run(path: Path, *flags: str) -> subprocess.CompletedProcess:
    """check_plan.py on a plan with the review of the fixtures beside it, unless it has its own."""
    if path.parent == PLANS:
        with tempfile.TemporaryDirectory() as folder:
            return run(Path(shutil.copy(path, Path(folder) / "plan.md")), *flags)
    if not (path.parent / "review.md").exists():
        shutil.copy(PLANS / "review.md", path.parent)
    return check(*flags, path)


def check(*args: Path | str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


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
    # Due and the review, plus Key, Priority and seven sections for each of 2 issues.
    assert len(warnings) == 2 + 2 * 9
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
    "key": ("Key: materialize", None, "'Key:"),
    "priority": (
        "Priority: p1",
        "**Issue 2 - Plan format carries due date, assignee and contract**",
        "'Priority:",
    ),
    "due": ("Due: 2026-11-28", None, "'Due:'"),
    "purpose": ("### Purpose", None, "Purpose"),
    "context": ("### Context", None, "Context"),
    "scope": ("### Scope", None, "Scope"),
    "deliverable": ("### Deliverable", "**Issue 1 - Issue hygiene check**", "Deliverable"),
    "acceptance": (
        "### Acceptance criteria and tests",
        "**Issue 5 - backlog-review skill**",
        "Acceptance criteria and tests",
    ),
    "decisions": (
        "### Decisions requiring approval",
        "**Issue 4 - PR evidence sections in next-issue and merge checks in ship**",
        "Decisions requiring approval",
    ),
    "review": (
        "### Review evidence",
        "**Issue 6 - Codex prompts and README for the new contract**",
        "Review evidence",
    ),
}


def test_strict_passes_a_plan_without_a_project(tmp_path):
    """Both trial-run agents failed --strict on a spec that had no GitHub Project."""
    plan = tmp_path / "plan.md"
    plan.write_text(drop_line(COMPLETE, "Project: Agent toolkit", None))
    strict = run(plan, "--strict")
    assert strict.returncode == 0, strict.stderr
    assert "Project" not in strict.stderr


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


# autorun-spec.md / autorun-plan.md: the spec and plan of workflow 1.9.0, which
# introduced `Covers:` and `Blocked by:` lines and the spec's Verification section.
AUTORUN_SPEC = PLANS / "autorun-spec.md"
AUTORUN = (PLANS / "autorun-plan.md").read_text()


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text)
    return path


def test_autorun_plan_covers_its_spec():
    proc = run(PLANS / "autorun-plan.md", "--strict", "--spec", str(AUTORUN_SPEC))
    assert proc.returncode == 0, proc.stderr


def test_uncovered_criterion_fails(tmp_path):
    """A plan that drops the only issue covering a criterion must not reach plan-issues."""
    plan = write(tmp_path, "plan.md", drop_line(AUTORUN, "Covers: 6"))
    proc = run(plan, "--spec", str(AUTORUN_SPEC))
    assert proc.returncode == 1
    assert "criterion 6 is covered by no issue" in proc.stderr


def test_covers_unknown_criterion_fails(tmp_path):
    plan = write(tmp_path, "plan.md", AUTORUN.replace("Covers: 6", "Covers: 6, 9", 1))
    proc = run(plan, "--spec", str(AUTORUN_SPEC))
    assert proc.returncode == 1
    assert "covers criterion 9, which the spec does not have" in proc.stderr


def test_spec_without_verification_row_fails(tmp_path):
    spec = AUTORUN_SPEC.read_text().splitlines()
    row = next(ln for ln in spec if ln.startswith("| 4 |"))
    spec_path = write(tmp_path, "spec.md", drop_line("\n".join(spec), row))
    proc = run(PLANS / "autorun-plan.md", "--spec", str(spec_path))
    assert proc.returncode == 1
    assert "criterion 4 has no Verification row" in proc.stderr


def test_blocked_by_cycle_fails(tmp_path):
    """Issue 3 is blocked by issue 2; making 2 wait for 3 leaves neither selectable."""
    text = AUTORUN.replace(
        "Priority: p1\nCovers: 2\nPremises",
        "Priority: p1\nCovers: 2\nBlocked by: Issue 3\nPremises",
        1,
    )
    assert text != AUTORUN
    proc = run(write(tmp_path, "plan.md", text))
    assert proc.returncode == 1
    assert "Blocked by cycle: issue 2 -> issue 3 -> issue 2" in proc.stderr


def test_blocked_by_unknown_issue_fails(tmp_path):
    proc = run(
        write(
            tmp_path,
            "plan.md",
            AUTORUN.replace("Blocked by: Issue 5\n", "Blocked by: Issue 11\n", 1),
        )
    )
    assert proc.returncode == 1
    assert "blocked by issue 11, which the plan does not have" in proc.stderr


def test_plan_without_new_lines_still_passes():
    for name in ("complete.md", "old-shape.md"):
        assert run(PLANS / name).returncode == 0
    assert all(
        i["covers"] == [] and i["blocked_by"] == []
        for i in check_plan.parse(COMPLETE.splitlines())["issues"]
    )


def test_parse_reads_covers_and_blocked_by():
    issues = check_plan.parse(AUTORUN.splitlines())["issues"]
    assert issues[0]["covers"] == [1, 2]
    assert issues[6]["blocked_by"] == [1, 2, 3, 4, 5, 6]


def test_single_issue_plan_without_milestone_passes():
    """A one-PR change needs no milestone; check_plan used to demand the heading."""
    proc = run(PLANS / "single.md", "--strict")
    assert proc.returncode == 0, proc.stderr
    assert "milestone: none (one-issue plan)" in proc.stdout


def test_two_issue_plan_without_milestone_still_fails(tmp_path):
    text = (PLANS / "sandbox.md").read_text()
    text = "\n".join(ln for ln in text.splitlines() if not ln.startswith("### Milestone:"))
    proc = run(write(tmp_path, "plan.md", text + "\n"))
    assert proc.returncode == 1
    assert "no '### Milestone:" in proc.stderr


SINGLE = (PLANS / "single.md").read_text()
SINGLE_SECTIONS = {
    "What happens today": "A single task creates an unnecessary milestone.",
    "Why change it this way?": "One issue can track the entire change.",
    "Deliverable": "`probe-single.txt` in the repo root.",
    "Acceptance criteria": "- `probe-single.txt` exists.",
    "Tests": "`test -f probe-single.txt` fails while the file is missing.",
}


@pytest.mark.parametrize("filler", ["", "TODO", "tbd", "-", "N/A", "...", "- TODO", "<!-- x -->"])
@pytest.mark.parametrize("section", list(SINGLE_SECTIONS))
def test_strict_refuses_empty_sections(tmp_path, section, filler):
    """Fails on check_plan before 1.10.0, which accepted a section whose heading existed with
    nothing under it: blanking all three sections of single.md exited 0 on 2026-12-06."""
    plan = tmp_path / "plan.md"
    plan.write_text(SINGLE.replace(SINGLE_SECTIONS[section], filler))
    message = f"issue 1: '### {section}' section is empty or only a placeholder"
    strict = run(plan, "--strict")
    assert strict.returncode == 1
    assert message in strict.stderr
    plain = run(plan)
    assert plain.returncode == 0
    assert f"WARN line 10: {message}" in plain.stderr


def test_a_field_line_or_bold_label_is_not_the_end_of_a_section(tmp_path):
    """Fails if a `Premises:` line opening a section, or a bold label inside it, hides the
    text after it, as in ml4t/courses' funnel-loop plan and complete.md."""
    body = "Premises: none - no data.\nRead each cited figure.\n\n**Scope:**\n- one file"
    plan = tmp_path / "plan.md"
    plan.write_text(SINGLE.replace(SINGLE_SECTIONS["Tests"], body))
    assert run(plan, "--strict").returncode == 0
    plan.write_text(SINGLE.replace(SINGLE_SECTIONS["Tests"], "Premises: none - no data.\n"))
    assert run(plan, "--strict").returncode == 1


@pytest.mark.parametrize(
    "name, strict, plain",
    [
        ("autorun-plan.md", 0, 0),
        ("autorun-spec.md", 1, 1),
        ("complete.md", 0, 0),
        ("old-shape.md", 1, 0),
        ("sandbox.md", 0, 0),
        ("select.md", 0, 0),
        ("single.md", 0, 0),
    ],
)
def test_existing_fixtures_still_pass(name, strict, plain):
    """Each fixture's verdict as check_plan gave it before the empty-section rule; fails if the
    rule flags a section that has content."""
    assert run(PLANS / name, "--strict").returncode == strict
    assert run(PLANS / name).returncode == plain


REVIEW_LINES = {
    "Behaviour": "- Behaviour: single probe issue",
    "Files": "- Files: those the Deliverable names",
    "Risk": "- Risk: a regression in the behaviour the Tests cover",
    "Size": "- Size: 200",
}


@pytest.mark.parametrize("item", list(REVIEW_LINES))
def test_strict_refuses_a_review_that_leaves_out_what_to_check(tmp_path, item):
    """An issue must say what its reviewer checks: the behaviour, the files and the risk.
    Fails on check_plan before 1.11.0, which had no Review section."""
    plan = tmp_path / "plan.md"
    plan.write_text(drop_line(SINGLE, REVIEW_LINES[item]))
    message = f"issue 1: '### Review' has no '{item}:' line"
    strict = run(plan, "--strict")
    assert strict.returncode == 1
    assert message in strict.stderr
    plain = run(plan)
    assert plain.returncode == 0
    assert f"WARN line 10: {message}" in plain.stderr


@pytest.mark.parametrize(
    "line",
    ["- Files:", "- Files: ", "**Files:**", "Filesystem: a.py"],
)
def test_a_review_line_without_content_does_not_count(tmp_path, line):
    plan = tmp_path / "plan.md"
    plan.write_text(SINGLE.replace(REVIEW_LINES["Files"], line))
    assert "'### Review' has no 'Files:' line" in run(plan, "--strict").stderr


@pytest.mark.parametrize(
    "line, problem",
    [
        ("- Size: 600", None),
        ("- **Size:** about 450 lines", None),
        ("- Size: 0", None),
        ("- Size: 300 lines of production code", None),
        ("- Size: 2,000; one issue because the unchanged suite proves the rename", None),
        ("- Size: 601", "is 601, more than 600"),
        ("- Size: 1,200", "is 1200, more than 600"),
        ("- Size: 400-900", "is 900, more than 600"),
        ("- Size: 900; one issue because", "is 900, more than 600"),
        ("- Size: 900; one issue because <reason>", "is 900, more than 600"),
        ("- Size: 900; one issue because `pytest -q` proves the rename", None),
        ("- Size: 200 to 400 lines (3 files, 900 with tests)", None),
        ("- Size: 900; one issue because  <reason>", "is 900, more than 600"),
        ("- Size: 200 lines to 900 lines", "does not start with a number of lines"),
        ("- Size: small", "does not start with a number of lines"),
        ("- Size: unknown (3 files)", "does not start with a number of lines"),
        ("- Size: 3 files", "does not start with a number of lines"),
        ("- Size: about 1.2k lines", "does not start with a number of lines"),
        ("- Size: one issue because 3 files change", "does not start with a number of lines"),
    ],
)
def test_a_large_issue_is_split_or_says_why_not(tmp_path, line, problem):
    """A plan of a few very large issues passed every check, and nobody was asked why."""
    plan = tmp_path / "plan.md"
    plan.write_text(SINGLE.replace(REVIEW_LINES["Size"], line))
    proc = run(plan, "--strict")
    assert proc.returncode == (1 if problem else 0), proc.stderr
    assert problem is None or f"issue 1: 'Size:' {problem}" in proc.stderr
    assert run(plan).returncode == 0


@pytest.mark.parametrize("line", ["Files: `a.py`", "* **Files:** `a.py`", "- files: a.py"])
def test_review_lines_parse_as_people_write_them(tmp_path, line):
    plan = tmp_path / "plan.md"
    plan.write_text(SINGLE.replace(REVIEW_LINES["Files"], line))
    assert run(plan, "--strict").returncode == 0


RESEARCH = (PLANS / "research.md").read_text()


@pytest.mark.parametrize("name", check_plan.RESEARCH_SECTIONS)
def test_a_research_issue_is_checked_against_the_research_form(tmp_path, name):
    """Fails when a research issue is asked for a Purpose, or may leave out its Method."""
    assert run(PLANS / "research.md", "--strict").returncode == 0
    proc = run(write(tmp_path, "plan.md", drop_line(RESEARCH, f"### {name}")), "--strict")
    assert proc.returncode == 1
    assert f"no '### {name}' section" in proc.stderr


@pytest.mark.parametrize("line", ["- Inspect: ", "- Risk: ", "- Size: "])
def test_review_evidence_names_what_is_inspected(tmp_path, line):
    found = next(ln for ln in RESEARCH.splitlines() if ln.startswith(line))
    proc = run(write(tmp_path, "plan.md", drop_line(RESEARCH, found)), "--strict")
    assert proc.returncode == 1
    assert f"'### Review evidence' has no '{line[2:-2]}:' line" in proc.stderr


def test_criteria_without_a_check_fail(tmp_path):
    """With one section for criteria and tests, criteria alone would fill it."""
    check = next(ln for ln in RESEARCH.splitlines() if ln.startswith("  - `"))
    proc = run(write(tmp_path, "plan.md", drop_line(RESEARCH, check)), "--strict")
    assert proc.returncode == 1
    assert "names no test or command" in proc.stderr


@pytest.mark.parametrize("name", ["What happens today", "Why change it this way?"])
def test_an_earlier_issue_keeps_its_form(tmp_path, name):
    """A plan under way must not fail because the form changed; its own gaps still show."""
    proc = run(write(tmp_path, "plan.md", drop_line(SINGLE, f"### {name}")), "--strict")
    assert proc.returncode == 1
    fails = [ln for ln in proc.stderr.splitlines() if "issue 1:" in ln]
    assert len(fails) == 1 and f"no '### {name}' section" in fails[0]


@pytest.mark.parametrize(
    "key, message",
    [
        ("probe-one", "issue 2: key 'probe-one' is already the key of issue 1"),
        ("Probe two", "issue 2: 'Key: Probe two' is not a slug"),
    ],
)
def test_shared_or_malformed_key_fails(tmp_path, key, message):
    """A key copied with its issue block would point two plan issues at one GitHub issue; one
    with spaces would not be read back from the marker, and each run would create a new issue."""
    text = (PLANS / "sandbox.md").read_text().replace("Key: probe-two", f"Key: {key}")
    proc = run(write(tmp_path, "plan.md", text))
    assert proc.returncode == 1
    line = next(n for n, row in enumerate(text.splitlines(), 1) if row.startswith("**Issue 2 "))
    assert f"line {line}: {message}" in proc.stderr


def test_a_title_over_60_characters_fails_strict(tmp_path):
    """A list of issues cuts a longer title, so that its end is never read."""
    heading = next(ln for ln in SINGLE.splitlines() if ln.startswith("**Issue 1 - "))
    for length, strict in ((60, 0), (61, 1)):
        text = SINGLE.replace(heading, f"**Issue 1 - {'t' * length}**")
        plan = write(tmp_path, "plan.md", text)
        proc = run(plan, "--strict")
        assert proc.returncode == strict, proc.stderr
        assert run(plan).returncode == 0
    line = text.splitlines().index(f"**Issue 1 - {'t' * 61}**") + 1
    assert f"line {line}: issue 1: the title has 61 characters, more than 60" in proc.stderr


REQUESTS = """## Requests

From `prompts/{name}`.

| Request | Outcome |
|---|---|
| One approval | Criteria 1 and 2 |
| A chart | Later: after the first report |

## Acceptance criteria
"""


def unit(tmp_path, spec: str, *prompts: str) -> subprocess.CompletedProcess:
    """check_plan.py on a work unit with this spec and these stored prompts."""
    for name in prompts:
        (tmp_path / "prompts").mkdir(exist_ok=True)
        (tmp_path / "prompts" / name).write_text("as typed\n")
    return run(PLANS / "autorun-plan.md", "--spec", str(write(tmp_path, "spec.md", spec)))


def with_requests(section: str) -> str:
    return AUTORUN_SPEC.read_text().replace("## Acceptance criteria\n", section, 1)


def test_a_stored_prompt_must_be_listed_in_the_spec(tmp_path):
    """A later message was stored and nobody compared the spec with it."""
    listed = with_requests(REQUESTS.format(name="a.md"))
    assert unit(tmp_path, listed, "a.md").returncode == 0
    proc = unit(tmp_path, listed, "a.md", "b.md")
    assert proc.returncode == 1 and "lists no request of prompts/b.md" in proc.stderr
    named_only = listed.replace("From `prompts/a.md`.", "From `prompts/a.md`.\n\nFrom `b.md`.")
    proc = unit(tmp_path, named_only, "a.md", "b.md")
    assert "lists no request of prompts/a.md" in proc.stderr
    proc = unit(tmp_path, AUTORUN_SPEC.read_text(), "a.md")
    assert proc.returncode == 1 and "no '## Requests' section" in proc.stderr


@pytest.mark.parametrize(
    ("outcome", "problem"),
    [("", "'A chart' has no outcome"), ("Criteria 2, 12 and 13", "names criterion 13")],
)
def test_each_request_has_an_outcome(tmp_path, outcome, problem):
    spec = with_requests(REQUESTS.format(name="a.md")).replace(
        "Later: after the first report", outcome
    )
    proc = unit(tmp_path, spec, "a.md")
    assert proc.returncode == 1 and problem in proc.stderr


REVIEW = (PLANS / "review.md").read_text()
FIRST = "1. The last issue names no command that fails without it: changed. It names one now.\n"
SECOND = "2. An option that no request needs: not changed. The user asked for it on 2026-12-28.\n"
SECTION = SINGLE[SINGLE.index("## Plan review") :]

UNSETTLED = {
    "no section": (SECTION, "", "no '## Plan review' section"),
    "a finding left out": (SECOND, "", "finding 2 of review.md has no answer"),
    "a finding copied without an answer": (
        SECOND,
        "2. An option that no request needs.\n",
        "finding 2 of review.md has no answer",
    ),
    "not changed, and no reason": (
        ": not changed. The user asked for it on 2026-12-28.",
        ": not changed.",
        "finding 2 of review.md has no answer",
    ),
    "answered in an earlier round only": (
        SECOND,
        f"\n### First round\n\n{SECOND}",
        "finding 2 of review.md has no answer",
    ),
}
# What review_plan.py leaves when it was stopped or refused; the answer that roborev 0.73 stores for
# a model that said nothing; an answer that stops in the middle; a file that someone else wrote.
UNFINISHED = {
    "interrupted": (REVIEW.replace("done", "running", 1), "is 'running', not 'done'"),
    "failed": (REVIEW.replace("done", "failed", 1), "is 'failed', not 'done'"),
    "empty": (REVIEW.split("\n")[0] + "\n\nNo review output generated\n", "empty or cut short"),
    "cut short": (REVIEW.replace("Findings: 2\n", ""), "empty or cut short"),
    "by hand": (REVIEW.split("\n", 2)[2], "no review.md beside it"),
    "missing": (None, "no review.md beside it"),
}


def write_reviewed(tmp_path: Path, plan: str, review: str | None) -> Path:
    if review is not None:
        write(tmp_path, "review.md", review)
    return write(tmp_path, "plan.md", plan)


@pytest.mark.parametrize("case", [*UNSETTLED, *UNFINISHED])
def test_plan_review_is_settled(tmp_path, case):
    """An empty review counted as one without findings would let any plan reach the user."""
    if case in UNSETTLED:
        old, new, message = UNSETTLED[case]
        assert SINGLE.count(old) == 1
        path = write_reviewed(tmp_path, SINGLE.replace(old, new), REVIEW)
    else:
        review, message = UNFINISHED[case]
        path = write_reviewed(tmp_path, SINGLE, review)
    strict = check("--strict", path)
    assert strict.returncode == 1
    assert message in strict.stderr and strict.stderr.count("check_plan: FAIL plan:") == 1
    assert check(path).returncode == 0


def test_a_review_without_findings_needs_no_answer(tmp_path):
    plan = SINGLE.replace(FIRST + SECOND, "It found nothing.\n")
    review = REVIEW.split("\n", 1)[0] + "\n\nNo finding for any question.\n\n**Findings: 0**\n"
    assert check("--strict", write_reviewed(tmp_path, plan, review)).returncode == 0


def test_a_numbered_list_in_an_issue_answers_no_finding(tmp_path):
    """The section stands before the issues, and no `## ` heading ends it there."""
    plan = SINGLE.replace(SECTION, "").replace(
        "**Issue 1 -", f"## Plan review\n\n{FIRST}\n**Issue 1 -"
    )
    plan = plan.replace("### Deliverable\n", f"### Deliverable\n\n{SECOND}")
    strict = check("--strict", write_reviewed(tmp_path, plan, REVIEW))
    assert "finding 2 of review.md has no answer" in strict.stderr


def unit_in(repo: Path, plan: str) -> Path:
    """The plan in a repository of its own, with its review."""
    repo.mkdir()
    return write_reviewed(repo, plan, REVIEW)


def test_two_plans_cover_one_spec(tmp_path):
    """Judged alone, each plan of a spec that spans two repositories fails."""
    first = drop_line(drop_line(AUTORUN, "Covers: 5"), "Covers: 6")
    second = SINGLE.replace("Priority: p2\n", "Priority: p2\nCovers: 5, 6\n", 1)
    here = unit_in(tmp_path / "here", first)
    there = unit_in(tmp_path / "there", second)
    flags = ("--strict", "--spec", AUTORUN_SPEC)
    assert check(*flags, here).returncode == 1
    assert check(*flags, there).returncode == 1
    both = check(*flags, here, there)
    assert both.returncode == 0, both.stderr
    assert f"OK {here}" in both.stdout and f"OK {there}" in both.stdout

    there.write_text(second.replace("Covers: 5, 6", "Covers: 5"))
    gap = check(*flags, here, there)
    assert gap.returncode == 1
    assert f"criterion 6 is covered by no issue of {here}, {there}" in gap.stderr
    assert "criterion 5" not in gap.stderr


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("**Issue 1 -", "**Issue 2 -", "expected 1..1 with no gaps"),
        ("Covers: 5, 6", "Covers: 5, 6, 9", "covers criterion 9, which the spec does not have"),
        ("Priority: p2\n", "", "no 'Priority: p0|p1|p2' line"),
    ],
)
def test_a_defect_in_the_second_plan_is_found_and_placed(tmp_path, old, new, message):
    """Only the first plan would be checked, or the line number would name no file."""
    second = SINGLE.replace("Priority: p2\n", "Priority: p2\nCovers: 5, 6\n", 1)
    assert old in second
    here = unit_in(tmp_path / "here", AUTORUN)
    there = unit_in(tmp_path / "there", second.replace(old, new, 1))
    proc = check("--strict", "--spec", AUTORUN_SPEC, here, there)
    assert proc.returncode == 1
    assert message in proc.stderr and str(there) in proc.stderr
    assert str(here) not in proc.stderr.replace(f"{here}, {there}", "")


def test_several_plans_need_a_spec(tmp_path):
    """Without the spec nothing says that the plans together cover it."""
    proc = check("--strict", PLANS / "complete.md", PLANS / "autorun-plan.md")
    assert proc.returncode == 2 and "--spec" in proc.stderr
