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

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
PROMPTS = ROOT / "codex" / "prompts"
CLAUDE_ONLY = {"delegate"}  # cross-session messaging has no Codex equivalent

CONTRACT = {
    "decompose": [
        *(f"{name}:" for name in check_plan.PLAN_FIELDS),
        "Priority: p0",
        *check_plan.ISSUE_SECTIONS,
        'check_plan.py" --strict --spec',
        "Covers:",
        "Blocked by: Issue",
        "starts with the test id or command",
    ],
    "plan-issues": [
        materialize.PARENT_MARKER,
        ih.PLAN_MARKER,
        materialize.TARGET_DATE,
        "Acceptance criteria",
        "backlog_review.py",
    ],
    "next-issue": [
        *(f"## {name}" for name in check_pr.SECTIONS),
        materialize.PARENT_MARKER,
        select_issue.CLAIM_MARKER,
        "select_issue.py",
        "--claim --who",
        "issue-<N>",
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
        *("assignee", "priority", "milestone", "parent", "Acceptance criteria"),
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
