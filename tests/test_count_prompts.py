"""count_prompts.py on transcripts reduced from the 2026-12-05 trial runs.

`tests/fixtures/transcripts/` holds `count_prompts.py --reduce` output for three sessions on
the same brief: Claude and Codex running workflow 1.9.0 through to three merged PRs each,
and Claude running workflow 1.8.2 (the baseline), which stopped after align until
`/decompose` was typed, and was left with Escape.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "e2e"))

import count_prompts as cp  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "transcripts"


def after_approval(path: Path) -> tuple[list[str], int]:
    found = cp.events(path)
    prompts = cp.prompts_after_approval(found, cp.APPROVAL)
    return [e.text for e in prompts], sum(e.kind == "merge" for e in found)


def test_codex_trial_ran_to_three_merges_without_a_prompt():
    """Fails if a Codex merge command goes unrecognised, which would leave no window end."""
    assert after_approval(FIXTURES / "codex-1.9.0.jsonl") == ([], 3)


def test_claude_trial_ran_to_three_merges_without_a_prompt():
    """Four merge commands: the merge guard refused the first try at #586, which passed the
    repo as `$R`, and the agent retried with the name written out."""
    assert after_approval(FIXTURES / "claude-1.9.0.jsonl") == ([], 4)


def test_baseline_needed_one_typed_command_after_approval():
    """Fails if Claude Code's injected interrupt marker is counted as a typed message."""
    prompts, merges = after_approval(FIXTURES / "claude-1.8.2-baseline.jsonl")
    assert merges == 0
    assert len(prompts) == 1 and "/workflow:decompose" in prompts[0]


def test_interview_answers_count_as_typed():
    """Fails if AskUserQuestion answers are dropped: the baseline interviewed six times."""
    found = cp.events(FIXTURES / "claude-1.8.2-baseline.jsonl")
    answers = [e for e in found if e.kind == "typed" and e.text.startswith("answer: ")]
    assert len(answers) == 6


def test_a_message_typed_while_the_agent_works_counts(tmp_path):
    """Fails if a `queued_command` attachment, how Claude Code records a message typed
    mid-turn, is skipped."""
    lines = (FIXTURES / "claude-1.9.0.jsonl").read_text().splitlines()
    go = next(
        i for i, ln in enumerate(lines) if json.loads(ln).get("message", {}).get("content") == "go"
    )
    queued = {
        "attachment": {
            "type": "queued_command",
            "prompt": "also handle tabs",
            "origin": {"kind": "human"},
        }
    }
    path = tmp_path / "t.jsonl"
    path.write_text("\n".join(lines[: go + 2] + [json.dumps(queued)] + lines[go + 2 :]) + "\n")
    assert after_approval(path) == (["also handle tabs"], 4)


def test_an_automation_turn_in_codex_is_not_typed(tmp_path):
    """Fails if a Codex turn started by a heartbeat or a peer agent counts as typed."""
    lines = (FIXTURES / "codex-1.9.0.jsonl").read_text().splitlines()
    extra = [
        {
            "type": "event_msg",
            "payload": {
                "type": "task_started",
                "turn_attribution": {"turn_trigger": trigger},
            },
        }
        for trigger in ("automation_heartbeat_scheduled", "user")
    ]
    message = {
        "type": "event_msg",
        "payload": {
            "type": "item_completed",
            "item": {"type": "UserMessage", "content": [{"type": "text", "text": "check in"}]},
        },
    }
    head, tail = lines[:5], lines[5:]
    rows = head + [json.dumps(extra[0]), json.dumps(message)] + tail
    path = tmp_path / "t.jsonl"
    path.write_text("\n".join(rows) + "\n")
    assert after_approval(path) == ([], 3)
    rows = head + [json.dumps(extra[1]), json.dumps(message)] + tail
    path.write_text("\n".join(rows) + "\n")
    assert after_approval(path) == (["check in"], 3)


def test_reduce_keeps_every_event(tmp_path, capsys):
    """Fails if `--reduce` drops a field the counter reads, so a fixture would lie."""
    for name in ("codex-1.9.0", "claude-1.9.0", "claude-1.8.2-baseline"):
        cp.main(["--reduce", str(FIXTURES / f"{name}.jsonl")])
        again = tmp_path / f"{name}.jsonl"
        again.write_text(capsys.readouterr().out)
        assert cp.events(again) == cp.events(FIXTURES / f"{name}.jsonl")


def test_a_task_notification_is_not_typed(tmp_path):
    """Fails if a user entry Claude Code injects when a background task ends counts as typed;
    it carries `origin.kind: task-notification`, as this session's own transcript shows."""
    lines = (FIXTURES / "claude-1.9.0.jsonl").read_text().splitlines()
    go = next(
        i for i, ln in enumerate(lines) if json.loads(ln).get("message", {}).get("content") == "go"
    )
    notification = {
        "type": "user",
        "origin": {"kind": "task-notification"},
        "message": {
            "content": "<task-notification>\n<status>completed</status>\n</task-notification>"
        },
    }
    path = tmp_path / "t.jsonl"
    path.write_text(
        "\n".join(lines[: go + 2] + [json.dumps(notification)] + lines[go + 2 :]) + "\n"
    )
    assert after_approval(path) == ([], 4)


def test_a_command_the_shell_runs_but_shlex_cannot_read(tmp_path):
    """Fails if one such command, here a heredoc whose body has an odd number of quotes
    (from the session that wrote this test), aborts the count. Its text decides, as in the
    merge guard: a merge when it names `gh pr merge`."""
    command = (FIXTURES / "unparseable-command.txt").read_text()
    lines = (FIXTURES / "claude-1.9.0.jsonl").read_text().splitlines()
    for extra, merges in (("", 4), ("\ngh pr merge 7 --squash", 5)):
        entry = {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "tool_use", "name": "Bash", "input": {"command": command + extra}}
                ]
            },
        }
        path = tmp_path / "t.jsonl"
        path.write_text("\n".join(lines[:-1] + [json.dumps(entry)]) + "\n")
        assert after_approval(path)[1] == merges
