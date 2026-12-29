"""Each Codex prompt carries the contract its canonical skill states.

The contract terms come from the scripts that enforce them, so a prompt that
paraphrases a check and drops a required field or section fails here.
"""

from __future__ import annotations

import re
from pathlib import Path

import backlog_review as br
import check_plan
import check_pr
import issue_hygiene as ih
import materialize
import pytest
import select_issue
import yaml

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
PROMPTS = ROOT / "codex" / "prompts"
CLAUDE_ONLY = {"delegate"}  # cross-session messaging has no Codex equivalent

CONTRACT = {
    "decompose": [
        *(f"{name}:" for name in check_plan.PLAN_FIELDS),
        "Priority: p0",
        "Key: <slug>",
        *check_plan.ISSUE_SECTIONS,
        *check_plan.RESEARCH_SECTIONS,
        "Kind: research",
        *(f"`{name}:`" for name in check_plan.REVIEW_LINES),
        'check_plan.py" --strict --spec',
        "Covers:",
        "Blocked by: Issue",
        "starts with the test id or command",
        f"split above {check_plan.MAX_LINES} lines",
        "one issue because <reason>",
        "the command fails before the work and passes after it",
        "a repeated or interrupted run",
        "review_plan.py",
        ": changed. <",
        ": not changed. <",
        "Never take a model of your\nown maker instead",
    ],
    "align": ["One check per criterion", "## Requests", "Never retype"],
    "plan-issues": [
        ih.PLAN_MARKER,
        materialize.KEY_MARKER.format("<slug>"),
        "`project` scope",
        materialize.TARGET_DATE,
        *check_plan.ISSUE_SECTIONS,
        "backlog_review.py",
    ],
    "next-issue": [
        *(f"## {name}" for name in check_pr.SECTIONS),
        select_issue.PARENT_MARKER,
        select_issue.CLAIM_MARKER,
        "select_issue.py",
        "--claim --who",
        "issue-<N>",
        f"more than {check_plan.MAX_LINES} added lines of production",
        "Requirement: <",
        "Cases: <",
        "Check: <",
    ],
    "ship": [
        *check_pr.SECTIONS,
        "--force",
        "<details><summary>",
        "verification milestone-check",
        "close_milestone.py",
        "--jq .visibility",
        "ask once",
    ],
    "backlog-review": [
        *br.CLASSES,
        f"{br.STALE_DAYS} days",
        str(br.JACCARD),
        "duplicate:N:M",
        "close:N",
        *("priority", "milestone", "Acceptance criteria"),
    ],
}

STEPS = sorted(p.parent.name for p in SKILLS.glob("*/SKILL.md"))


def text(step: str) -> tuple[str, str]:
    return (SKILLS / step / "SKILL.md").read_text(), (PROMPTS / f"{step}.md").read_text()


def scripts(markdown: str) -> set[str]:
    return set(re.findall(r"/(\w+\.py)\b", markdown))  # invoked by path, not named in prose


def test_every_portable_skill_has_a_prompt():
    missing = [s for s in STEPS if s not in CLAUDE_ONLY and not (PROMPTS / f"{s}.md").exists()]
    assert missing == []


@pytest.mark.parametrize("path", sorted(SKILLS.glob("*/SKILL.md")), ids=lambda p: p.parent.name)
def test_skill_header_parses_as_strict_yaml(path):
    """Codex drops a skill whose header is not valid YAML; an apostrophe inside a single-quoted
    description did that to plan-issues."""
    header = yaml.safe_load(path.read_text().split("---\n")[1])
    assert header["name"] == path.parent.name
    assert header["description"]


@pytest.mark.parametrize("step", sorted(CONTRACT))
def test_contract_terms_in_skill_and_prompt(step):
    skill, prompt = text(step)
    assert [t for t in CONTRACT[step] if t not in skill] == [], "canonical skill"
    assert [t for t in CONTRACT[step] if t not in prompt] == [], "Codex prompt"


@pytest.mark.parametrize("step", [s for s in STEPS if s not in CLAUDE_ONLY])
def test_prompt_runs_the_scripts_the_skill_runs(step):
    skill, prompt = text(step)
    assert sorted(scripts(skill) - scripts(prompt)) == []
    on_disk = {p.name for p in SKILLS.glob("*/*.py")}
    assert sorted(scripts(skill) - on_disk) == []


def section(markdown: str, heading: str) -> str:
    start = markdown.find(f"\n## {heading}\n")
    if start < 0:
        return ""
    end = markdown.find("\n## ", start + 1)
    return markdown[start : end if end > 0 else None]


def test_align_intake_rules_in_both_surfaces():
    """Codex and Claude must classify a request the same way at intake."""
    skill, prompt = text("align")
    intake = section(skill, "Intake")
    assert "| Work | GitHub objects |" in intake
    assert intake.count("\n   |") == 5  # header, rule, three structure rows
    assert intake == section(prompt, "Intake")


CHAIN = {
    "align": "decompose",
    "decompose": "plan-issues",
    "plan-issues": "next-issue",
    "next-issue": "ship",
    "ship": "next-issue",
}
STOP = """Stop and ask the user only when:

- a check still fails after two fix attempts;
- the work needs a decision the spec does not settle;
- an action needs the user's confirmation: merging to the default branch or
  releasing in a public repo, deleting or overwriting work, sending email;
- a usage limit is reached."""
HANDS_BACK = re.compile(
    r"(?i)next step is `/|name the next step|is the next verb|`/\S+` is next"
    r"|tell(?:ing)? the user[^\n]*`/|suggest `/(?:decompose|next-issue|ship)`"
)


@pytest.mark.parametrize("step", [s for s in CHAIN if s != "align"])
def test_no_step_after_the_approval_enters_plan_mode(step):
    """Leaving Claude Code's plan mode asks the user to approve the plan. In the 1.8.2 trial
    run decompose stopped on that question; in the 1.9.0 run Claude skipped the step's own
    instruction to avoid it."""
    skill, _ = text(step)
    assert "EnterPlanMode" not in skill
    assert not re.search(r"(?i)(?<!not )\benter plan mode\b", skill)


@pytest.mark.parametrize("step", sorted(CHAIN))
def test_chain_continues(step):
    """Each step runs the next one itself, under the same four stop conditions."""
    skill, prompt = text(step)
    after = CHAIN[step]
    assert STOP in skill and STOP in prompt, "stop conditions differ from the canonical list"
    assert f"invoke the `{after}` skill" in skill
    assert f"read and follow `~/.codex/prompts/{after}.md`" in prompt
    assert HANDS_BACK.findall(skill) == [], "canonical skill hands the next step to the user"
    assert HANDS_BACK.findall(prompt) == [], "Codex prompt hands the next step to the user"
    if after == "next-issue":  # with two milestones open, the default picks either
        for surface in (skill, prompt):
            assert "--milestone '<title>'" in section(surface, "Continue")


def test_the_user_approves_once_and_sees_the_issues():
    """Two approvals, one for the spec and one for the plan, or none before issues exist."""
    for surface in text("align"):
        assert 'Do not ask for a "yes" here' in surface
    skill, prompt = text("decompose")
    for name in ("Check the sequence", "Get the one approval"):
        assert section(skill, name) and section(skill, name) == section(prompt, name)
    for surface in (skill, prompt):
        assert "Once the user approved the plan" in section(surface, "Continue")


UNIT_FILES = {
    "align": ["prompts/", "spec.md", "plan.md", "issues/<N>-<slug>/", "result.md"],
    "decompose": ["prompts/", "spec.md", "plan.md"],
    "next-issue": ["prompts/", "spec.md", "issues/<N>-<slug>/", "result.md"],
    "ship": ["result.md"],
}


@pytest.mark.parametrize("step", sorted(UNIT_FILES))
def test_the_steps_agree_on_the_work_unit(step):
    """One step writes where the next does not read. `align` defines the layout; each step
    names the parts it reads or writes, and no other place below a unit."""
    layout = section((SKILLS / "align" / "SKILL.md").read_text(), "The work unit")
    for surface in text(step):
        assert [name for name in UNIT_FILES[step] if name not in surface] == []
        below = set(re.findall(r"<work-unit>/([\w.]+)", surface))
        assert sorted(name for name in below if name not in layout) == []


ASKED_WHEN = "Ask the user only when the objective, a criterion, the scope or the cost changes."


def test_the_steps_agree_on_changing_a_plan():
    """One step asks for every change, another for none; or a step names no way to do it."""
    skill, prompt = (section(t, "When the plan changes") for t in text("plan-issues"))
    assert skill.replace('"<skill-dir>/update_issues.py"', "X") == prompt.replace(
        "<toolkit>/skills/plan-issues/update_issues.py", "X"
    )
    for step in ("plan-issues", "ship"):
        for surface in text(step):
            assert ASKED_WHEN in " ".join(surface.replace("**", "").split()), step
    for step in ("plan-issues", "ship", "next-issue"):
        for surface in text(step):
            assert "## Changes" in surface and "update_issues.py" in surface, step
    for step in ("decompose", "ship"):
        for surface in text(step):
            assert '"When the plan changes"' in surface, step


@pytest.mark.parametrize("heading", ["The work unit", "From the request to the spec"])
def test_align_states_the_unit_alike_in_both_surfaces(heading):
    skill, prompt = text("align")
    assert section(skill, heading) and section(skill, heading) == section(prompt, heading)


BLOCKS = {
    "Goal": ["Purpose", "Goal", "Ends when"],
    "Outcome": ["Purpose", "Outcome", "Results", "Left open", "Not checked"],
}
SURFACES = [*SKILLS.glob("*/SKILL.md"), *PROMPTS.glob("*.md")]


def test_purpose_and_record_have_one_form():
    """A program reads both blocks; a line renamed in one skill is lost for its sessions."""
    shown = {name: set() for name in BLOCKS}
    for path in SURFACES:
        for block in re.findall(r"```\n(Purpose: .*?)```", path.read_text(), re.S):
            fields = [line.split(":")[0] for line in block.splitlines()]
            assert fields in BLOCKS.values(), path
            shown[fields[1]].add(f"{path.parent.name}/{path.name}")
    assert shown["Goal"] == {"delegate/SKILL.md"}
    assert shown["Outcome"] == {
        "delegate/SKILL.md",
        "next-issue/SKILL.md",
        "prompts/next-issue.md",
    }


@pytest.mark.parametrize("step", ["next-issue", "ship"])
def test_named_issue_ends_the_session(step):
    """The exception stands before the instruction to go on, on both hosts."""
    for surface in text(step):
        go_on = section(surface, "Continue")
        assert "ession for one issue" in go_on.split("Any other session goes on:")[0]
        assert "ends" in section(surface, "A session for one issue") or step == "ship"
    skill, prompt = (section(s, "A session for one issue") for s in text(step))
    assert skill == prompt


def test_the_plan_is_reviewed_before_the_approval():
    """The user would approve a plan whose findings are still open."""
    skill, prompt = text("decompose")
    reviewed = section(skill, "Have the plan reviewed")
    assert reviewed.replace("<skill-dir>", "<toolkit>/skills/decompose") == section(
        prompt, "Have the plan reviewed"
    )
    for surface in (skill, prompt):
        order = [
            surface.find(f"\n## {h}\n") for h in ("Have the plan reviewed", "Get the one approval")
        ]
        assert 0 < order[0] < order[1]
        assert "what the review changed" in section(surface, "Get the one approval")


SUPERVISES = "A supervisor starts workers"


@pytest.mark.parametrize("step", ["plan-issues", "ship"])
def test_supervisor_starts_workers(step):
    """A supervisor that is sent to next-issue implements the issues in its own context."""
    sections = {
        section(surface, SUPERVISES) for s in ("plan-issues", "ship") for surface in text(s)
    }
    assert len(sections) == 1
    rule = sections.pop()
    assert "workbench start --role worker --issue <owner>/<repo>#<N>" in rule
    assert "does not run next-issue" in rule and "implements nothing" in rule
    for surface in text(step):
        named = [
            m.start() for m in re.finditer(r"next-issue` skill|prompts/next-issue\.md", surface)
        ]
        others = surface.index("Any other session goes on:")
        assert surface.index(SUPERVISES, surface.index("\n## Continue\n")) < others
        assert named and min(named) > others, "sent to next-issue before the exception"
        assert "run next-issue (below)" not in surface


def test_a_worker_leaves_the_merge_to_its_supervisor():
    for surface in text("next-issue"):
        rule = " ".join(section(surface, "A session for one issue").split())
        assert (
            "Where a supervisor runs the milestone, leave the PR ready and do not run ship" in rule
        )
        assert "under a supervisor it leaves the PR ready" in section(surface, "Continue")
