"""review_plan.py: who reviews a plan, which texts the reviewer gets, and what counts as a review.

`roborev` is a stand-in on the PATH that answers in the form of roborev 0.73, read off real jobs of
2026-12-29. The repository and its worktree are real.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import check_plan
import pytest
import review_plan

PLANS = Path(__file__).parent / "fixtures" / "plans"
ANSWER = "1. **Issue 2.** `spec.md:4` is covered by no issue. Add one.\n\nFindings: 1"
STAND_IN = f"""#!{sys.executable}
import json, os, sys
from pathlib import Path

log = Path(os.environ["ROBOREV_LOG"])
says = json.loads(Path(os.environ["ROBOREV_SAYS"]).read_text())
args = sys.argv[1:]
calls = log.read_text().splitlines() if log.exists() else []
option = lambda name: args[args.index(name) + 1]
call = {{"command": args[0], "cwd": os.getcwd(), "args": args}}
if args[0] == "run":
    call["prompt"] = sys.stdin.read()
log.write_text("\\n".join([*calls, json.dumps(call)]) + "\\n")
if args[0] == "run":
    if "refused" in says:
        sys.exit("Error: enqueue failed: " + says["refused"])
    print(json.dumps({{"job_id": 41 + sum('"run"' in c[:20] for c in calls), "status": "queued"}}))
elif args[0] == "wait":
    if says.get("stop"):
        os.kill(os.getppid(), 9)
    if "error" in says:
        sys.exit("Error: review failed: " + says["error"])
elif "error" in says:
    sys.exit("Error: no review found for job " + option("--job"))
else:
    begun = [json.loads(c)["args"] for c in calls if '"run"' in c[:20]][-1]
    job = {{"agent": begun[begun.index("--agent") + 1], "model": begun[begun.index("--model") + 1]}}
    print(json.dumps({{"job": {{**job, **says.get("job", {{}})}}, "output": says["output"]}}))
"""


@pytest.fixture
def roborev(tmp_path, monkeypatch):
    """Sets what the stand-in says, and reads what it was asked."""
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "roborev").write_text(STAND_IN)
    (folder / "roborev").chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")
    monkeypatch.setenv("ROBOREV_LOG", str(tmp_path / "calls"))
    monkeypatch.setenv("ROBOREV_SAYS", str(tmp_path / "says"))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s")
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)

    class Stand:
        def says(self, **answer) -> None:
            (tmp_path / "says").write_text(json.dumps({"output": ANSWER, **answer}))

        def asked(self, command: str = "run") -> list[dict]:
            log = tmp_path / "calls"
            calls = map(json.loads, log.read_text().splitlines()) if log.exists() else []
            return [c for c in calls if c["command"] == command]

    stand = Stand()
    stand.says()
    return stand


def git(where: Path, *args: str) -> str:
    who = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
    done = subprocess.run(["git", *who, *args], cwd=where, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@pytest.fixture
def unit(tmp_path) -> Path:
    """A work unit in a worktree; the main checkout holds an older plan and no messages."""
    main = tmp_path / "main"
    (main / "work").mkdir(parents=True)
    (main / "work" / "spec.md").write_text("old spec\n")
    (main / "work" / "plan.md").write_text("old plan\n")
    git(main, "init", "-q")
    git(main, "add", ".")
    git(main, "commit", "-qm", "old")
    git(main, "worktree", "add", "-q", str(tmp_path / "tree"))
    work = tmp_path / "tree" / "work"
    (work / "prompts").mkdir()
    (work / "prompts" / "a.md").write_text("I want a report.\n")
    (work / "spec.md").write_text("new spec\n")
    git(tmp_path / "tree", "add", ".")
    git(tmp_path / "tree", "commit", "-qm", "new")
    (work / "plan.md").write_text("new plan, not committed\n")
    return work


def review(unit: Path, *more: str) -> int:
    return review_plan.main([str(unit / "plan.md"), *more])


def state(unit: Path) -> str:
    return check_plan.review_state((unit / "review.md").read_text())[0]


OTHER = {
    "claude": ("CLAUDE_CODE_SESSION_ID", "codex", "gpt-"),
    "codex": ("CODEX_THREAD_ID", "claude-code", "claude-"),
}


@pytest.mark.parametrize("maker", OTHER)
def test_reviewer_is_of_the_other_maker(unit, roborev, monkeypatch, maker):
    """roborev may answer with its backup agent when the wanted one is not available."""
    session, agent, model = OTHER[maker]
    for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(session, "s")
    assert review(unit) == 0
    (asked,) = roborev.asked()
    args = asked["args"]
    assert args[args.index("--agent") + 1] == agent
    assert args[args.index("--model") + 1].startswith(model)
    assert state(unit) == "done" and ANSWER in (unit / "review.md").read_text()

    own = next(a for m, (_, a, _) in OTHER.items() if m != maker)
    (unit / "plan.md").write_text("another plan\n")
    roborev.says(job={"agent": own})
    assert review(unit) == 1
    assert state(unit) == "failed"


def test_an_unknown_maker_is_asked_for(unit, roborev, monkeypatch):
    """Codex started by Claude carries the marks of both; a guess could pick its own maker."""
    monkeypatch.setenv("CODEX_THREAD_ID", "t")
    with pytest.raises(SystemExit):
        review(unit)
    assert roborev.asked() == []
    assert review(unit, "--maker", "codex") == 0


def test_prompt_carries_the_plan_of_the_worktree(unit, roborev, tmp_path):
    assert review(unit) == 0
    (asked,) = roborev.asked()
    assert Path(asked["cwd"]) == tmp_path / "main"
    for text in ("I want a report.\n", "new spec\n", "new plan, not committed\n"):
        assert text in asked["prompt"]
    assert "old plan" not in asked["prompt"]
    assert git(unit, "rev-parse", "HEAD") in asked["prompt"]
    assert "Findings: <number>" in asked["prompt"]


FAILURES = {
    "refused": {"refused": "no review agent available"},
    "model unknown": {"error": "the 'gpt-x' model is not supported"},
    "empty": {"output": "No review output generated"},
    "cut short": {"output": "1. **Issue 2.** `spec.md:4` is cov"},
}


@pytest.mark.parametrize("case", FAILURES)
def test_a_failed_review_is_tried_twice_and_never_counts(unit, roborev, case, capsys):
    roborev.says(**FAILURES[case])
    assert review(unit) == 1
    assert len(roborev.asked()) == 2
    assert state(unit) == "failed"
    assert next(iter(FAILURES[case].values())) in capsys.readouterr().err
    roborev.says()
    assert review(unit) == 0
    assert state(unit) == "done" and not (unit / "review-1.md").exists()


def stopped(unit: Path) -> int:
    script = review_plan.__file__
    return subprocess.run([sys.executable, script, str(unit / "plan.md")]).returncode


def test_an_interrupted_review_is_taken_up_again(unit, roborev):
    """A tool call that timed out would start, and pay for, the same review again."""
    roborev.says(stop=True)
    assert stopped(unit) == -9
    assert state(unit) == "running"
    roborev.says()
    assert review(unit) == 0
    assert len(roborev.asked()) == 1
    assert state(unit) == "done"


def test_an_interrupted_review_of_older_texts_is_not_taken_up(unit, roborev):
    roborev.says(stop=True)
    stopped(unit)
    (unit / "plan.md").write_text("changed since\n")
    roborev.says()
    assert review(unit) == 0
    assert "changed since" in roborev.asked()[-1]["prompt"] and len(roborev.asked()) == 2


def test_a_further_round_keeps_the_earlier_reviews(unit, roborev):
    (unit / "review.md").write_text("written by hand\n")
    review(unit)
    roborev.says(output="Findings: 0")
    review(unit)
    assert (unit / "review-1.md").read_text() == "written by hand\n"
    assert ANSWER in (unit / "review-2.md").read_text()
    assert "Findings: 0" in (unit / "review.md").read_text()


def strict_check(plan: Path) -> tuple[int, str]:
    done = subprocess.run(
        [sys.executable, check_plan.__file__, "--strict", str(plan)], capture_output=True, text=True
    )
    return done.returncode, done.stderr


def test_two_plans_in_one_folder_keep_their_reviews(unit, roborev):
    """The review of the second plan took the place of the first plan's, which then judged it."""
    first, second = unit / "plan.md", unit / "plan-b.md"
    for plan in (first, second):  # both answer findings 1 and 2
        plan.write_text((PLANS / "single.md").read_text())

    roborev.says(output="About the first.\n\nFindings: 2")
    assert review_plan.main([str(first)]) == 0
    assert strict_check(first)[0] == 0
    code, problems = strict_check(second)
    assert code == 1 and "no plan-b.review.md beside it" in problems

    roborev.says(output="About the second.\n\nFindings: 3")
    assert review_plan.main([str(second)]) == 0
    assert "About the first." in (unit / "review.md").read_text()
    assert strict_check(first) == (0, "")
    code, problems = strict_check(second)
    assert code == 1 and "finding 3 of plan-b.review.md has no answer" in problems

    roborev.says(output="About the second, again.\n\nFindings: 2")
    assert review_plan.main([str(second)]) == 0
    assert "About the second.\n" in (unit / "plan-b.review-1.md").read_text()
    assert strict_check(second)[0] == 0
    assert sorted(p.name for p in unit.glob("*review*")) == [
        "plan-b.review-1.md",
        "plan-b.review.md",
        "review.md",
    ]


@pytest.mark.parametrize("missing", ["roborev", "spec.md"])
def test_nothing_is_asked_when_something_is_missing(unit, roborev, monkeypatch, missing):
    if missing == "roborev":
        monkeypatch.setattr(review_plan.shutil, "which", lambda name: None)
    else:
        (unit / missing).unlink()
    with pytest.raises(SystemExit) as stop:
        review(unit)
    assert stop.value.code == 2
    assert roborev.asked() == [] and not (unit / "review.md").exists()
