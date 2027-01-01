#!/usr/bin/env python3
"""Have a plan reviewed by a model of the other maker, before the user sees it.

    review_plan.py [--maker claude|codex] <work-unit>/plan.md

Sends `review-prompt.md`, with the full texts of `prompts/*.md`, `spec.md` and the plan, to the
reviewer through `roborev run`, and writes its answer beside the plan: to `review.md` for `plan.md`,
and to `<name>.review.md` for a plan `<name>.md` of another name. The texts come from the folder
named, so a plan that only a worktree holds is reviewed as it stands there. The reviewer itself runs
in the main checkout, because Codex must not run in a worktree, and is told the commit of the code.

The first line of the review says how the review went: `running`, `failed` or `done`.
`check_plan.py --strict` accepts only `done`. A run that was interrupted is taken up again by the
same command: it waits for the review that is under way, unless the texts changed. A finished
review is kept as `review-1.md` or `<name>.review-1.md` (then `-2`) when a further round starts.

Exit status: 0 reviewed, 1 the review failed twice, 2 refused or usage error. Stdlib, `git` and
`roborev`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_plan import finding_count, review_path, review_state  # noqa: E402

# Agent and model of the reviewer, by the maker of the plan.
REVIEWERS = {
    "claude": ("codex", "gpt-6.3-astra"),
    "codex": ("claude-code", "claude-opus-5-6"),
}
SESSIONS = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_THREAD_ID"}


def run(*command: str, cwd: Path, text: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(command, cwd=cwd, input=text, capture_output=True, text=True)


def this_maker() -> str | None:
    """The maker of the agent that runs this; None when neither or both have left their mark."""
    found = [maker for maker, name in SESSIONS.items() if os.environ.get(name)]
    return found[0] if len(found) == 1 else None


def plan_texts(plan: Path) -> str:
    """The user's messages, the spec and the plan, each whole and under its name."""
    unit = plan.parent
    files = [*sorted(unit.glob("prompts/*.md")), unit / "spec.md", plan]
    return "\n".join(
        f'<file name="{path.relative_to(unit)}">\n{path.read_text(encoding="utf-8")}\n</file>\n'
        for path in files
    )


def main_checkout(unit: Path) -> tuple[Path, str]:
    """The main checkout of the repository that holds `unit`, and the commit of `unit`'s own."""
    listed = run("git", "worktree", "list", "--porcelain", cwd=unit)
    commit = run("git", "rev-parse", "HEAD", cwd=unit)
    if listed.returncode or commit.returncode:
        raise ValueError(f"{unit} is in no git repository with a commit")
    return Path(listed.stdout.splitlines()[0].removeprefix("worktree ")), commit.stdout.strip()


def review_prompt(unit: Path, commit: str, texts: str) -> str:
    where = (
        "The texts below are the plan under review. Your checkout may hold older ones or none.\n"
        f"They are about the code at commit {commit}. Where your checkout differs, read a\n"
        f"file with `git show {commit}:<path>`. Other files of the work unit are in {unit}.\n"
    )
    asked = Path(__file__).with_name("review-prompt.md").read_text(encoding="utf-8")
    return f"{asked}\n{where}\n{texts}"


def start(prompt: str, checkout: Path, reviewer: tuple[str, str]) -> tuple[str | None, str]:
    """(job, "") of the review that was started, or (None, reason)."""
    agent, model = reviewer
    options = ("--agent", agent, "--model", model, "--reasoning", "high", "--label", "plan-review")
    begun = run("roborev", "run", "--json", *options, cwd=checkout, text=prompt)
    try:
        return str(json.loads(begun.stdout)["job_id"]), ""
    except (ValueError, KeyError):  # refused, or skipped by a setting of the repository
        return None, (begun.stderr or begun.stdout).strip()


def collect(job: str, checkout: Path, reviewer: tuple[str, str]) -> tuple[str, str]:
    """("done", the review) once the job has ended, or ("failed", reason)."""
    waited = run("roborev", "wait", "--quiet", "--job", job, cwd=checkout)
    shown = run("roborev", "show", "--json", "--job", job, cwd=checkout)
    if shown.returncode:
        return "failed", (waited.stderr or shown.stderr).strip()
    record = json.loads(shown.stdout)
    used = (record["job"].get("agent"), record["job"].get("model"))
    if used != reviewer:  # roborev may fall back to another agent
        return "failed", f"the review came from {used}, wanted {reviewer}"
    if finding_count(record["output"]) is None:
        return "failed", f"no 'Findings: <number>' line in the answer:\n{record['output']}"
    return "done", record["output"].strip()


def keep_earlier(review: Path) -> None:
    """A finished review, or one written by hand, moves to the next free `-<n>.md` beside it."""
    if not review.exists():
        return
    state = review_state(review.read_text(encoding="utf-8"))
    if state and state[0] != "done":
        return
    count = 1
    while (kept := review.with_name(f"{review.stem}-{count}.md")).exists():
        count += 1
    review.rename(kept)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("plan", type=Path)
    ap.add_argument("--maker", choices=REVIEWERS, help="of the plan; default: this session's")
    args = ap.parse_args(argv)
    plan = args.plan.resolve()
    maker = args.maker or this_maker()
    if maker is None:
        ap.error("cannot tell whether Claude or Codex wrote the plan; pass --maker")
    if not shutil.which("roborev"):
        ap.error("roborev is not installed, so nobody has reviewed the plan")
    try:
        texts = plan_texts(plan)
        checkout, commit = main_checkout(plan.parent)
    except (OSError, ValueError) as exc:
        ap.error(str(exc))

    reviewer = REVIEWERS[maker]
    digest = hashlib.sha256(f"{reviewer}{texts}".encode()).hexdigest()[:12]
    review = review_path(plan)

    def write(state: str, job: str | None, text: str) -> None:
        by = f"plan by {maker}, review by {' '.join(reviewer)}"
        header = f"<!-- plan-review: {state}, job {job or 'none'}, texts {digest}, {by} -->"
        review.write_text(f"{header}\n\n{text}\n", encoding="utf-8")

    found = review_state(review.read_text(encoding="utf-8")) if review.exists() else None
    under_way = found[1] if found and (found[0], found[2]) == ("running", digest) else None
    keep_earlier(review)
    prompt = review_prompt(plan.parent, commit, texts)
    for job in (under_way, None):
        reason = ""
        if job is None:
            job, reason = start(prompt, checkout, reviewer)
        if job:
            write("running", job, "The review has not ended.")
            state, reason = collect(job, checkout, reviewer)
            if state == "done":
                write("done", job, reason)
                print(f"reviewed: {finding_count(reason)} findings in {review}")
                return 0
        write("failed", job, reason)
        print(f"review_plan: attempt failed: {reason}", file=sys.stderr)
    print("review_plan: failed twice; the plan has no review", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
