"""save_prompt.py copies what the user typed, whole, and nothing else.

The transcripts are built in the form that Claude Code 2.1 and Codex 0.1 write; the entry
fields were read off real sessions of 2026-12-28.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import save_prompt as sp

REQUEST = (
    "I'd like a report on borrow rates.\n\n"
    "- compare *three* venues\n"
    "- later: a chart -- not now\n\n"
    "    indented = 'kept'\n\nÜber-long lines stay as they are: " + "word " * 400 + "end"
)
T1, T2, T3 = (f"2026-12-28T17:39:{s}.446Z" for s in ("08", "30", "55"))


def claude(text, at=T1, **more) -> dict:
    return {
        "type": "user",
        "timestamp": at,
        "origin": {"kind": "human"},
        "message": {"role": "user", "content": text},
        **more,
    }


def codex_turn(text: str, at=T1, trigger="user") -> list[dict]:
    started = {"type": "task_started", "turn_attribution": {"turn_trigger": trigger}}
    item = {"type": "UserMessage", "content": [{"type": "text", "text": text}]}
    return [
        {"type": "event_msg", "timestamp": at, "payload": started},
        {
            "type": "event_msg",
            "timestamp": at,
            "payload": {"type": "item_completed", "item": item},
        },
    ]


def transcript(tmp_path: Path, *entries: dict, name="session-1") -> Path:
    path = tmp_path / f"{name}.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return path


def save(unit: Path, source: Path, *more: str) -> int:
    return sp.main(
        ["--unit", str(unit), "--topic", "borrow-rates", "--transcript", str(source), *more]
    )


def stored(unit: Path) -> list[str]:
    """The text of each stored prompt without the line that names its session, sorted."""
    files = (unit / "prompts").glob("*.md")
    return sorted(f.read_text().split("\n\n", 1)[1].removesuffix("\n") for f in files)


def test_a_claude_message_is_stored_word_for_word(tmp_path):
    paste = f'see below\n<pasted_content id="d218">\n{REQUEST}\n</pasted_content id="d218">'
    source = transcript(tmp_path, claude(REQUEST), claude([{"type": "text", "text": paste}], T2))
    assert save(tmp_path / "unit", source, "--take", "1", "2") == 0
    assert stored(tmp_path / "unit") == [REQUEST, f"see below\n{REQUEST}"]


def test_a_codex_message_is_stored_word_for_word(tmp_path):
    source = transcript(tmp_path, *codex_turn(REQUEST), *codex_turn("go on", T2, "daemon_recovery"))
    assert save(tmp_path / "unit", source) == 0
    assert stored(tmp_path / "unit") == [REQUEST]


def test_the_arguments_of_a_slash_command_are_the_message(tmp_path):
    def command(arguments: str) -> str:
        return (
            "<command-message>workflow:align</command-message>\n"
            f"<command-name>/workflow:align</command-name>\n<command-args>{arguments}</command-args>"
        )

    source = transcript(tmp_path, claude(command(REQUEST)), claude(command(""), T2))
    assert save(tmp_path / "unit", source) == 0
    assert stored(tmp_path / "unit") == [REQUEST]


def test_a_message_typed_while_the_agent_works_is_found(tmp_path):
    queued = {"type": "queued_command", "prompt": "also Sundays", "origin": {"kind": "human"}}
    source = transcript(
        tmp_path, claude(REQUEST), {"type": "attachment", "timestamp": T2, "attachment": queued}
    )
    assert save(tmp_path / "unit", source) == 0
    assert stored(tmp_path / "unit") == ["also Sundays"]


INJECTED = {
    "tool result": claude(
        [
            {"type": "tool_result", "tool_use_id": "t", "content": "42"},
            {"type": "text", "text": "a note the program adds beside the result"},
        ],
        T2,
    ),
    "compaction summary": claude("This session is being continued", T2, isCompactSummary=True),
    "skill text": claude("Base directory for this skill", T2, isMeta=True),
    "another agent": claude("please stop", T2, origin={"kind": "peer"}),
    "command output": claude("<local-command-stdout>ok</local-command-stdout>", T2),
    "interrupt": claude([{"type": "text", "text": "[Request interrupted by user]"}], T2),
    "queued notice": {
        "type": "attachment",
        "timestamp": T2,
        "attachment": {
            "type": "queued_command",
            "prompt": "<task-notification>done</task-notification>",
            "origin": {"kind": "task-notification"},
        },
    },
}


@pytest.mark.parametrize("entry", INJECTED.values(), ids=INJECTED)
def test_injected_messages_are_never_stored(tmp_path, entry):
    source = transcript(tmp_path, claude(REQUEST), entry)
    assert [text for _, text in sp.messages(source)] == [REQUEST]


def test_a_second_run_stores_nothing_new(tmp_path, capsys):
    source = transcript(tmp_path, claude(REQUEST))
    save(tmp_path / "unit", source)
    (file,) = (tmp_path / "unit" / "prompts").iterdir()
    file.write_text(file.read_text() + "a note someone added\n")
    before = file.read_text()
    assert save(tmp_path / "unit", source) == 0
    assert "already stored" in capsys.readouterr().out
    assert [p.read_text() for p in (tmp_path / "unit" / "prompts").iterdir()] == [before]


def test_another_message_of_the_same_minute_gets_its_own_file(tmp_path):
    source = transcript(tmp_path, claude("first"), claude("second", T2), claude("third", T3))
    assert save(tmp_path / "unit", source, "--take", "1", "2", "3") == 0
    names = sorted(p.name for p in (tmp_path / "unit" / "prompts").iterdir())
    assert len(names) == 3 and names[0].endswith("-borrow-rates-2.md")
    assert stored(tmp_path / "unit") == ["first", "second", "third"]


def test_a_missing_message_stores_none_of_the_others(tmp_path):
    source = transcript(tmp_path, claude(REQUEST))
    assert save(tmp_path / "unit", source, "--take", "1", "2") == 1
    assert not (tmp_path / "unit").exists()


@pytest.mark.parametrize("ignored", [False, True])
def test_a_public_repository_is_refused(tmp_path, monkeypatch, ignored):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    if ignored:
        (repo / ".gitignore").write_text("work/\n")
    real = sp.run

    def run(*command, cwd):
        if command[0] == "gh":
            return subprocess.CompletedProcess(command, 0, "PUBLIC\n", "")
        return real(*command, cwd=cwd)

    monkeypatch.setattr(sp, "run", run)
    source = transcript(tmp_path, claude(REQUEST))
    assert save(repo / "work" / "unit", source) == (0 if ignored else 2)
    assert (repo / "work").exists() is ignored


def test_the_running_session_is_found_by_its_id(tmp_path, monkeypatch):
    for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    a = tmp_path / "claude" / "projects" / "-home-u-repo" / "abc-1.jsonl"
    b = tmp_path / "codex" / "sessions" / "2026" / "12" / "28" / "rollout-2026-12-28T1-def-2.jsonl"
    for path in (a, b):
        path.parent.mkdir(parents=True)
        path.write_text("")
    assert sp.find_transcript(None) is None
    monkeypatch.setenv("CODEX_THREAD_ID", "def-2")
    assert sp.find_transcript(None) == b
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "abc-1")
    assert sp.find_transcript(None) == a
    assert sp.find_transcript("../abc-1") is None


def start_message(words: str, goal: str | None = None) -> str:
    """The message of `workbench start --role supervisor`, in its form of 2026-12-29."""
    goal = " ".join(words.split())[:1000] if goal is None else goal
    return f"""Purpose: plan {goal[:120]}
Goal: {goal}
Ends when: The milestone is closed.

# Role: milestone supervisor

You own one milestone: its issues, their order, and the judgement that each one is done.

Follow $align. Ask once for approval of the spec and the issues together, then create the issues.
{words}

When you stop only to wait for an event, end the reply with one line of this form instead:
Waiting for: OWNER/REPO#N merged - then <your next step>

Only when the work is finished, end your last reply with this record, one line per field.
Purpose: plan {goal[:120]}
Outcome: <what is true now and the evidence>"""


@pytest.mark.parametrize(
    "words",
    ["I want a report on borrow rates.", REQUEST, "Fix it.\nFix it.\n\nWhen you stop only"],
    ids=["one line", "longer than the goal", "repeats itself"],
)
def test_start_message_is_left_out(tmp_path, words):
    """The instructions of the start would be read, and reviewed, as requests of the user."""
    claude_unit, codex_unit = tmp_path / "claude", tmp_path / "codex"
    message = start_message(words)
    save(claude_unit, transcript(tmp_path, claude(message)))
    save(codex_unit, transcript(tmp_path, *codex_turn(message), name="session-2"))
    assert stored(claude_unit) == stored(codex_unit) == [words]


def test_a_start_whose_words_cannot_be_told_apart_is_refused(tmp_path, capsys):
    """The goal of a start for an issue is the issue's title, not what the user wrote."""
    source = transcript(tmp_path, claude(start_message("Mind the holidays.", "Rates are right")))
    assert save(tmp_path / "unit", source) == 2
    assert not (tmp_path / "unit").exists()
    assert "yourself, unchanged" in capsys.readouterr().err
