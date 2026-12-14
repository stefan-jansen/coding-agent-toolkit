"""The Stop hook keeps a Claude session working while it holds an unblocked claim.

The defect it exists for: a session that claimed an issue ends its turn with the
work unfinished and no stated reason, and nothing resumes it. The hook runs as
Claude Code runs it, a subprocess reading the event on stdin, with `gh` replaced by
a stub that answers `gh search prs` with the JSON GitHub returned for real claim
PRs (shape captured 2026-12-13).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import claim_stop_guard as guard
import pytest

SCRIPT = Path(guard.__file__)
SID = "1f4e4af9-4e8f-4d36-9469-52bd522e11fa"
OTHER = "3142f21b-1521-42f1-8597-ddb52469a194"


def claim_pr(number: int, who: str, extra: str = "") -> dict:
    return {
        "body": f"Closes #{number}.\n\n<!-- next-issue:claim -->\nclaimed by {who}\n{extra}",
        "number": number,
        "url": f"https://github.com/o/r/pull/{number}",
    }


def run_hook(tmp_path: Path, prs, event: dict | None = None, gh_exit: int = 0):
    """Run the hook with a `gh` stub that prints `prs` as the search result."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (tmp_path / "search.json").write_text(json.dumps(prs))
    stub = bin_dir / "gh"
    stub.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> "{tmp_path}/calls"\n'
        f'[ {gh_exit} -eq 0 ] || {{ echo "HTTP 503" >&2; exit {gh_exit}; }}\n'
        f'cat "{tmp_path}/search.json"\n'
    )
    stub.chmod(0o755)
    payload = {"session_id": SID, "hook_event_name": "Stop", "stop_hook_active": False}
    payload.update(event or {})
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return (json.loads(proc.stdout) if proc.stdout.strip() else None), proc


def test_own_unblocked_claim_blocks_the_stop(tmp_path):
    """Fails if the hook lets a session end its turn holding an open claim."""
    answer, _ = run_hook(tmp_path, [claim_pr(37, f"Mac claude {SID}")])
    assert answer["decision"] == "block"
    assert "https://github.com/o/r/pull/37" in answer["reason"]


def test_a_blocker_line_lets_the_turn_end(tmp_path):
    """Fails if a recorded `Blocked:` line still traps the session."""
    pr = claim_pr(37, f"Mac claude {SID}", "\nBlocked: needs Stefan's OK to merge to main\n")
    answer, _ = run_hook(tmp_path, [pr])
    assert answer is None


def test_only_unblocked_claims_are_listed(tmp_path):
    blocked = claim_pr(37, f"ws claude {SID}", "Blocked: CI token expired, Stefan renews\n")
    answer, _ = run_hook(tmp_path, [blocked, claim_pr(38, f"ws claude {SID}")])
    assert "pull/38" in answer["reason"] and "pull/37" not in answer["reason"]


def test_an_empty_blocked_label_does_not_count(tmp_path):
    answer, _ = run_hook(tmp_path, [claim_pr(37, f"ws claude {SID}", "Blocked:\n")])
    assert answer["decision"] == "block"


def test_another_sessions_claim_does_not_block(tmp_path):
    """Fails if a PR that only mentions this session id, claimed by another, blocks it."""
    pr = claim_pr(28, f"Mac claude {OTHER}", f"\nFollows up the work of session {SID}.\n")
    answer, _ = run_hook(tmp_path, [pr])
    assert answer is None


def test_a_codex_claim_with_the_same_id_does_not_block(tmp_path):
    answer, _ = run_hook(tmp_path, [claim_pr(28, f"ws codex {SID}")])
    assert answer is None


def test_a_pr_without_the_claim_marker_does_not_block(tmp_path):
    pr = {"body": f"claimed by ws claude {SID}\n", "number": 5, "url": "https://x/5"}
    answer, _ = run_hook(tmp_path, [pr])
    assert answer is None


@pytest.mark.parametrize(
    "pending",
    [
        {"background_tasks": [{"id": "t1", "type": "shell", "status": "running"}]},
        {"session_crons": [{"id": "c1", "schedule": "0 9 * * 1-5", "recurring": True}]},
    ],
)
def test_pending_background_work_lets_the_turn_end_without_a_search(tmp_path, pending):
    """Fails if a session waiting on its own CI watch or wakeup is forced to spin."""
    answer, _ = run_hook(tmp_path, [claim_pr(37, f"ws claude {SID}")], pending)
    assert answer is None
    assert not (tmp_path / "calls").exists()


def test_a_github_failure_lets_the_turn_end_and_says_why(tmp_path):
    """Fails if a GitHub outage traps every session in a block loop, or passes silently."""
    answer, proc = run_hook(tmp_path, [claim_pr(37, f"ws claude {SID}")], gh_exit=1)
    assert answer is None
    assert "not checked" in proc.stderr and "503" in proc.stderr


def test_the_search_is_for_open_prs_naming_this_session(tmp_path):
    run_hook(tmp_path, [])
    call = (tmp_path / "calls").read_text().split()
    assert call[:2] == ["search", "prs"] and f'"{SID}"' in call
    assert call[call.index("--state") + 1] == "open"


def test_no_session_id_lets_the_turn_end(tmp_path):
    answer, _ = run_hook(tmp_path, [claim_pr(37, f"ws claude {SID}")], {"session_id": ""})
    assert answer is None
