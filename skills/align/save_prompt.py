#!/usr/bin/env python3
"""Store what the user typed in this session, word for word, in a work unit.

    save_prompt.py --list
    save_prompt.py --unit <work-unit> --topic <slug> [--take N ...]
                   [--session ID | --transcript FILE]

Copies messages from the session's own transcript to
`<work-unit>/prompts/YYYY-MM-DD-HHMM-<slug>.md`, one file per message, with a first line that
names the session and the time. Without `--take` it copies the latest message; `--list` prints
the messages with the numbers `--take` accepts, 1 being the latest. A message that is already
stored is skipped, and no stored file is changed.

A typed message, in a Claude Code transcript, is a user entry with text content that is not a
tool result, meta entry, compaction summary or sidechain, and whose origin is `human` or absent;
or a `queued_command` attachment, which is how a message typed while the agent works arrives. In
a Codex rollout it is a `UserMessage` item in a turn that no automation, peer agent or recovery
started. A slash command counts with its arguments, the text after the command; without
arguments it is no message.

The message with which `workbench start` opens a session holds instructions around the user's words:
`Purpose:`, `Goal:` and `Ends when:` lines before them and a closing form after them. Only the words
are stored. They are found as the text that the `Goal:` line repeats in one line, cut at 1,000
characters. When the goal is something else, such as the title of an issue, the message is refused.

It refuses a work unit in a public GitHub repository unless git ignores the file, because the
text may hold what is not meant for others. Exit status: 0 stored or already there, 1 no such
message, 2 refused or usage error. Stdlib; `gh` only for the visibility.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

CODEX_NOT_TYPED = {
    "automation_heartbeat_scheduled",
    "app_tool_send_message",
    "daemon_recovery",
    "capacity_retry_automatic",
    "resume_interrupted_task",
    "guardian_review",
}
# Text Claude Code writes as a user entry itself: command output, and the marker Escape leaves.
CLAUDE_INJECTED = (
    "<local-command-stdout>",
    "<local-command-stderr>",
    "<bash-stdout>",
    "<bash-stderr>",
    "<system-reminder>",
    "[Request interrupted by user",
)
COMMAND = re.compile(r"<command-name>.*?</command-name>", re.S)
ARGUMENTS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
PASTE_TAG = re.compile(r"^[ \t]*</?pasted_content(?: [^>\n]*)?>[ \t]*\n?", re.M)
START = re.compile(r"Purpose: \w+ .*\nGoal: (.+)\nEnds when: .+\n")
START_CLOSING = "\n\nWhen you stop only to wait for an event, end the reply"
GOAL_CHARS = 1000  # `workbench start` cuts the goal here
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def text_of(content) -> str:
    """The text of a message, without the parts the program added to it."""
    if isinstance(content, list):
        parts = (p.get("text") or "" for p in content if p.get("type") == "text")
        return "\n".join(p for p in parts if not p.startswith(CLAUDE_INJECTED))
    return content or ""


def claude_typed(entry: dict) -> str | None:
    """The text a person typed in this entry of a Claude Code transcript, else None."""
    attachment = entry.get("attachment") or {}
    if attachment.get("type") == "queued_command":  # typed while the agent was working
        source, content = attachment, attachment.get("prompt")
    elif entry.get("type") == "user":
        source, content = entry, (entry.get("message") or {}).get("content")
    else:
        return None
    if any(source.get(k) for k in ("isMeta", "isCompactSummary", "isSidechain")):
        return None
    origin = source.get("origin")
    if isinstance(origin, dict) and origin.get("kind") not in (None, "human"):
        return None
    if isinstance(content, list) and any(p.get("type") == "tool_result" for p in content):
        return None
    text = text_of(content)
    return text if text.strip() and not text.startswith(CLAUDE_INJECTED) else None


def codex_typed(entry: dict, trigger: list) -> str | None:
    """The same for a Codex rollout; `trigger` keeps what started the current turn."""
    payload = entry.get("payload") or {}
    if entry.get("type") != "event_msg":
        return None
    if payload.get("type") == "task_started":
        trigger[0] = (payload.get("turn_attribution") or {}).get("turn_trigger")
    item = payload.get("item") or {}
    if payload.get("type") != "item_completed" or item.get("type") != "UserMessage":
        return None
    if trigger[0] in CODEX_NOT_TYPED:
        return None
    parts = (c for c in item.get("content") or [] if isinstance(c, dict))
    return "\n".join(c.get("text") or "" for c in parts)


def own_words(typed: str) -> str:
    """The message without the markup the program put around it."""
    if COMMAND.search(typed):
        given = ARGUMENTS.search(typed)
        typed = given.group(1) if given else ""
    return without_start(PASTE_TAG.sub("", typed).strip())


def without_start(message: str) -> str:
    """The user's words in the message that opened the session; the message when none are found."""
    head = START.match(message)
    end = message.rfind(START_CLOSING)
    if not head or end < 0:
        return message
    lines = message[head.end() : end].split("\n")
    for first in range(len(lines)):
        words = "\n".join(lines[first:]).strip()
        if " ".join(words.split())[:GOAL_CHARS].strip() == head.group(1).strip():
            return words
    return message


def messages(transcript: Path) -> list[tuple[str, str]]:
    """(time, text) of every message the user typed, the latest first."""
    found, trigger = [], [None]
    with transcript.open(encoding="utf-8") as lines:
        for line in lines:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:  # the last line while the program is writing it
                continue
            typed = codex_typed(entry, trigger) if "payload" in entry else claude_typed(entry)
            if typed and (words := own_words(typed)):
                found.append((entry.get("timestamp") or "", words))
    return sorted(found, key=lambda m: m[0], reverse=True)


def find_transcript(session: str | None) -> Path | None:
    """The transcript of the named session, by default the one this command runs in."""
    if not session:
        session = os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CODEX_THREAD_ID")
    if not session or not re.fullmatch(r"[\w-]+", session):
        return None
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    found = [
        *claude.glob(f"projects/*/{session}.jsonl"),
        *codex.glob(f"sessions/*/*/*/rollout-*-{session}.jsonl"),
    ]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def local_time(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone()


def store(folder: Path, transcript: Path, stamp: str, text: str, topic: str) -> tuple[Path, bool]:
    """The file that holds the message, and whether it was written now."""
    source = f"<!-- as typed, {stamp}, session {transcript.stem} -->"
    for path in sorted(folder.glob("*.md")):
        if path.read_text(encoding="utf-8").split("\n", 1)[0] == source:
            return path, False
    folder.mkdir(parents=True, exist_ok=True)
    name, count = f"{local_time(stamp):%Y-%m-%d-%H%M}-{topic}", 1
    while True:
        path = folder / (f"{name}.md" if count == 1 else f"{name}-{count}.md")
        try:
            with path.open("x", encoding="utf-8") as file:
                file.write(f"{source}\n\n{text}\n")
            return path, True
        except FileExistsError:
            count += 1


def run(*command: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True)


def is_public(folder: Path) -> bool:
    """Whether a file in `folder` would reach a public GitHub repository when committed."""
    there = next(p for p in (folder, *folder.parents) if p.is_dir())
    if run("git", "check-ignore", "-q", str(folder / "prompt.md"), cwd=there).returncode != 1:
        return False  # 0: ignored; 128: not in a git repository
    seen = run("gh", "repo", "view", "--json", "visibility", "--jq", ".visibility", cwd=there)
    if seen.returncode:
        print("save_prompt: note: cannot tell whether this repository is public", file=sys.stderr)
    return seen.stdout.strip() == "PUBLIC"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--unit", type=Path, help="work unit directory")
    ap.add_argument("--topic", help="slug for the file name, such as borrow-rates")
    ap.add_argument("--take", type=int, nargs="+", default=[1], metavar="N", help="see --list")
    ap.add_argument("--list", action="store_true", help="print the messages and store nothing")
    ap.add_argument("--session", help="session id; default: the session that runs this")
    ap.add_argument("--transcript", type=Path, help="transcript file, in place of --session")
    args = ap.parse_args(argv)
    if not args.list and not (args.unit and args.topic and SLUG.fullmatch(args.topic)):
        ap.error("--unit and --topic (a-z, 0-9, single dashes) are required")

    transcript = args.transcript or find_transcript(args.session)
    if transcript is None or not transcript.is_file():
        print("save_prompt: no transcript of this session; pass --transcript", file=sys.stderr)
        return 1
    found = messages(transcript)
    if args.list:
        for number, (stamp, text) in enumerate(found, 1):
            print(f"{number:>3}  {local_time(stamp):%Y-%m-%d %H:%M}  {len(text):>6}  {text[:90]!r}")
        return 0 if found else 1
    if missing := [n for n in args.take if not 1 <= n <= len(found)]:
        print(f"save_prompt: no message {missing}; the session has {len(found)}", file=sys.stderr)
        return 1
    if held := [n for n in args.take if START.match(found[n - 1][1])]:
        print(
            f"save_prompt: message {held} opened the session, and the user's words in it cannot be"
            " told from the instructions. Write them to prompts/ yourself, unchanged.",
            file=sys.stderr,
        )
        return 2
    folder = args.unit.resolve() / "prompts"
    if is_public(folder):
        print(
            f"save_prompt: refused, {folder} belongs to a public repository. Use a work unit in"
            " the private planning repository, or have git ignore this one.",
            file=sys.stderr,
        )
        return 2
    for number in sorted(set(args.take), reverse=True):  # the earliest message first
        path, new = store(folder, transcript, *found[number - 1], args.topic)
        print(f"{'stored' if new else 'already stored'}: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
