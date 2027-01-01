"""The step scripts run under the oldest Python a host's `python3` may be.

The SKILL.md files run each script as `python3 <script>`. On macOS an agent shell
whose PATH puts /usr/bin first gets Apple's Python 3.9, and a script that imports
a newer stdlib name (`datetime.UTC`, 3.11) dies at import before doing anything.
These tests run every script under FLOOR through `uv`, the interpreter that the
rest of the suite never uses.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

FLOOR = "3.9"
ROOT = Path(__file__).resolve().parent.parent
PLANS = Path(__file__).parent / "fixtures" / "plans"
ARGPARSE_SCRIPTS = [
    "align/save_prompt.py",
    "backlog-review/backlog_review.py",
    "backlog-review/issue_hygiene.py",
    "backlog-review/reconcile.py",
    "decompose/review_plan.py",
    "next-issue/select_issue.py",
    "plan-issues/materialize.py",
    "plan-issues/update_issues.py",
    "ship/check_pr.py",
]


def run_floor(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["uv", "run", "--no-project", "--python", FLOOR, "python", *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )


@pytest.mark.parametrize("script", ARGPARSE_SCRIPTS)
def test_script_imports_and_parses_arguments_on_floor(script):
    proc = run_floor(str(ROOT / "skills" / script), "--help")
    assert proc.returncode == 0, proc.stderr


def test_check_plan_reports_a_numbering_gap_on_floor(tmp_path):
    """Runs the error path, which a --help run never reaches."""
    plan = tmp_path / "plan.md"
    plan.write_text((PLANS / "complete.md").read_text().replace("**Issue 3 -", "**Issue 4 -", 1))
    proc = run_floor(str(ROOT / "skills" / "decompose" / "check_plan.py"), str(plan))
    assert proc.returncode == 1, proc.stderr
    assert "expected 1..6 with no gaps" in proc.stderr


def test_rest_builds_typed_fields_on_floor():
    """`rest` with int and bool fields: GitHub-marked tests are the only other callers."""
    snippet = (
        "import json, sys; sys.path.insert(0, 'skills/backlog-review')\n"
        "import issue_hygiene as ih\n"
        "calls = []\n"
        "ih.gh = lambda *a, stdin=None: calls.append(list(a)) or ''\n"
        "ih.rest('repos/o/r/labels', 'POST', n=1, flag=True, name='x', ids=['a'])\n"
        "print(json.dumps(calls))"
    )
    proc = run_floor("-c", snippet)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == [
        [
            "api",
            "-X",
            "POST",
            "repos/o/r/labels",
            "-F",
            "n=1",
            "-F",
            "flag=true",
            "-f",
            "name=x",
            "-f",
            "ids[]=a",
        ]
    ]


def test_claim_stop_guard_runs_on_floor():
    """The Stop hook runs under the host's python3; an import error would turn the guard off."""
    proc = subprocess.run(
        ["uv", "run", "--no-project", "--python", FLOOR, "python"]
        + [str(ROOT / "skills" / "next-issue" / "claim_stop_guard.py")],
        input='{"hook_event_name": "Stop", "session_crons": [{"id": "c"}], "session_id": "x"}',
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert proc.returncode == 0 and proc.stdout == "", proc.stderr
