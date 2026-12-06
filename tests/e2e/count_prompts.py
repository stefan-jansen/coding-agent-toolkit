#!/usr/bin/env python3
"""Count the messages a person typed between a spec's approval and the last PR merge.

    python3 tests/e2e/count_prompts.py <transcript.jsonl> [--approval REGEX]

Reads a Claude Code transcript (`~/.claude/projects/<dir>/<session>.jsonl`) or a
Codex rollout (`~/.codex/sessions/.../rollout-*.jsonl`). The approval is the first
typed message matching `--approval`; the window ends at the last command that
merges a pull request, found with the merge guard's parser, or at the end of the
transcript when nothing was merged. Prints the count and each message, and exits
0 when the count is 0, 1 when it is not, 2 when no message matches the approval.

A typed message, in a Claude transcript, is a user entry with text content that is
not a tool result, meta entry, compaction summary or sidechain, and whose origin is
`human` or absent (a typed slash command has none); task notifications and other
injected entries carry another origin. The interrupt marker Escape leaves has no
origin and is skipped by its text; whatever the person types after it counts. A
message typed while the agent works arrives as a `queued_command` attachment, and an
answer to AskUserQuestion as its tool result; both count. In a Codex rollout it is a
`UserMessage` item in a turn not started by an automation, a peer agent or a recovery.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "ship"))

import merge_guard  # noqa: E402

APPROVAL = r"^\s*(go|yes|approved?|lgtm|ok)\b"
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
    "[Request interrupted by user",
)


@dataclass
class Event:
    line: int
    kind: str  # "typed" or "merge"
    text: str


def text_of(content) -> str:
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content if p.get("type") == "text")
    return content or ""


def claude_events(entry: dict, line: int, asks: set) -> list[Event]:
    """Merges and typed messages; `asks` collects AskUserQuestion ids, whose answers are typed."""
    content = (entry.get("message") or {}).get("content")
    if entry.get("type") == "assistant" and isinstance(content, list):
        found = []
        for part in content:
            if part.get("type") != "tool_use":
                continue
            if part.get("name") == "AskUserQuestion":
                asks.add(part.get("id"))
            command = (part.get("input") or {}).get("command", "")
            if part.get("name") == "Bash" and merge_guard.is_merge(command, "/"):
                found.append(Event(line, "merge", command))
        return found
    attachment = entry.get("attachment") or {}
    if attachment.get("type") == "queued_command":  # typed while the agent was working
        if (attachment.get("origin") or {}).get("kind") in (None, "human"):
            return [Event(line, "typed", text_of(attachment.get("prompt")))]
        return []
    if entry.get("type") != "user":
        return []
    if entry.get("isMeta") or entry.get("isCompactSummary") or entry.get("isSidechain"):
        return []
    origin = entry.get("origin")
    if isinstance(origin, dict) and origin.get("kind") not in (None, "human"):
        return []
    if isinstance(content, list) and any(p.get("type") == "tool_result" for p in content):
        return [
            Event(line, "typed", "answer: " + text_of(p.get("content")))
            for p in content
            if p.get("type") == "tool_result" and p.get("tool_use_id") in asks
        ]
    content = text_of(content)
    if not content or content.startswith(CLAUDE_INJECTED):
        return []
    return [Event(line, "typed", content)]


def codex_command(item: dict) -> str:
    command = item.get("command") or ""
    if isinstance(command, list):
        return (
            command[-1] if len(command) == 3 and command[1] in ("-lc", "-c") else " ".join(command)
        )
    return command


def codex_events(entry: dict, line: int, trigger: list) -> list[Event]:
    payload = entry.get("payload") or {}
    if entry.get("type") != "event_msg":
        return []
    if payload.get("type") == "task_started":
        trigger[0] = (payload.get("turn_attribution") or {}).get("turn_trigger")
        return []
    if payload.get("type") != "item_completed":
        return []
    item = payload.get("item") or {}
    if item.get("type") == "UserMessage" and trigger[0] not in CODEX_NOT_TYPED:
        text = " ".join(c.get("text", "") for c in item.get("content", []) if isinstance(c, dict))
        return [Event(line, "typed", text)]
    if item.get("type") == "CommandExecution":
        command = codex_command(item)
        if merge_guard.is_merge(command, "/"):
            return [Event(line, "merge", command)]
    return []


def events(path: Path) -> list[Event]:
    found, trigger, asks = [], [None], set()
    for line, raw in enumerate(path.read_text().splitlines(), 1):
        try:
            entry = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if "payload" in entry:
            found += codex_events(entry, line, trigger)
        else:
            found += claude_events(entry, line, asks)
    return found


def reduced(entry: dict, asks: set) -> dict | None:
    """The entry with only the fields this script reads; None when it reads nothing."""
    fields = ("type", "origin", "isMeta", "isCompactSummary", "isSidechain")
    keep = {k: entry[k] for k in fields if k in entry}
    if "payload" in entry:
        payload = entry["payload"] or {}
        item = payload.get("item") or {}
        if entry.get("type") != "event_msg":
            return None
        if payload.get("type") == "task_started":
            attribution = {
                "turn_trigger": (payload.get("turn_attribution") or {}).get("turn_trigger")
            }
            return {
                "type": "event_msg",
                "payload": {"type": "task_started", "turn_attribution": attribution},
            }
        if payload.get("type") == "item_completed" and item.get("type") == "UserMessage":
            item = {"type": "UserMessage", "content": item.get("content")}
        elif payload.get("type") == "item_completed" and item.get("type") == "CommandExecution":
            item = {"type": "CommandExecution", "command": codex_command(item)}
            if not merge_guard.is_merge(item["command"], "/"):
                return None
        else:
            return None
        return {"type": "event_msg", "payload": {"type": "item_completed", "item": item}}
    attachment = entry.get("attachment") or {}
    if attachment.get("type") == "queued_command":
        fields = ("type", "prompt", "origin")
        return {"attachment": {k: attachment[k] for k in fields if k in attachment}}
    content = (entry.get("message") or {}).get("content")
    if entry.get("type") == "assistant" and isinstance(content, list):
        parts = []
        for p in content:
            if p.get("type") == "tool_use" and p.get("name") == "AskUserQuestion":
                asks.add(p.get("id"))
                parts.append({"type": "tool_use", "name": "AskUserQuestion", "id": p.get("id")})
            command = (p.get("input") or {}).get("command", "")
            if (
                p.get("type") == "tool_use"
                and p.get("name") == "Bash"
                and merge_guard.is_merge(command, "/")
            ):
                parts.append({"type": "tool_use", "name": "Bash", "input": {"command": command}})
        return {**keep, "message": {"content": parts}} if parts else None
    if entry.get("type") != "user":
        return None
    if any(entry.get(k) for k in ("isMeta", "isCompactSummary", "isSidechain")):
        return {**keep, "message": {"content": ""}}
    if isinstance(content, list):
        content = [
            p
            if p.get("type") == "text"
            else {
                **{k: p[k] for k in ("type", "tool_use_id") if k in p},
                **({"content": p.get("content")} if p.get("tool_use_id") in asks else {}),
            }
            for p in content
        ]
    return {**keep, "message": {"content": content}}


def prompts_after_approval(found: list[Event], approval: str) -> list[Event] | None:
    """Typed messages after the approval and before the last merge; None: no approval."""
    pattern = re.compile(approval, re.I)
    start = next(
        (i for i, e in enumerate(found) if e.kind == "typed" and pattern.search(e.text)), None
    )
    if start is None:
        return None
    merges = [i for i, e in enumerate(found) if e.kind == "merge" and i > start]
    end = merges[-1] if merges else len(found)
    return [e for e in found[start + 1 : end] if e.kind == "typed"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("transcript", type=Path)
    parser.add_argument("--approval", default=APPROVAL, help=f"default: {APPROVAL}")
    parser.add_argument(
        "--reduce",
        action="store_true",
        help="print the transcript reduced to the fields this script reads, as a test fixture",
    )
    args = parser.parse_args(argv)
    if args.reduce:
        asks = set()
        for raw in args.transcript.read_text().splitlines():
            try:
                entry = reduced(json.loads(raw), asks)
            except json.JSONDecodeError:
                continue
            if entry:
                print(json.dumps(entry))
        return 0
    found = events(args.transcript)
    prompts = prompts_after_approval(found, args.approval)
    if prompts is None:
        print(f"no typed message matches the approval pattern {args.approval!r}")
        return 2
    merges = sum(e.kind == "merge" for e in found)
    print(
        f"{len(prompts)} typed messages between the approval and the last merge"
        f" ({merges} merge commands)"
    )
    for e in prompts:
        print(f"  line {e.line}: {e.text[:100]!r}")
    return 0 if not prompts else 1


if __name__ == "__main__":
    sys.exit(main())
