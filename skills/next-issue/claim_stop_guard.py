#!/usr/bin/env python3
"""Stop hook: refuse to end a Claude turn while this session holds unblocked claimed work.

Reads the hook input on stdin. A session holds a claim when an open PR body carries
next-issue's claim marker with `claimed by <host> claude <session_id>`. The turn may
end when each such PR body has a `Blocked: <reason>` line (the session waits on a
person or an event it cannot cause), or while a background task or a scheduled
wakeup of this session is pending, since that wakes the session again. Otherwise the
hook answers `{"decision": "block"}` with the PR URLs.

The PRs are found by a GitHub search for the session id, so a claim in any
repository counts. Any `gh` failure lets the turn end, with the reason on stderr:
the hook must never trap a session on a GitHub outage.

Stdlib plus `gh`; reuses select_issue.py beside this file.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import select_issue  # noqa: E402

BLOCKED = re.compile(r"^Blocked: *\S", re.MULTILINE)


def claimed_prs(session_id: str) -> list[dict]:
    """Open PRs whose claim names this Claude session."""
    proc = subprocess.run(
        ["gh", "search", "prs", f'"{session_id}"', "--state", "open", "--limit", "100"]
        + ["--json", "number,url,body"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
    prs = json.loads(proc.stdout or "[]")
    return [
        pr for pr in prs if (select_issue.claimant(pr) or "").split()[-2:] == ["claude", session_id]
    ]


def reason(prs: list[dict]) -> str:
    urls = "\n".join(f"- {pr['url']}" for pr in prs)
    return (
        "This session holds claimed work with no recorded blocker:\n"
        f"{urls}\n"
        "Continue the work now. If it cannot go on without a person or an event this"
        " session cannot cause (a stop condition of the skill), add one line"
        " `Blocked: <what is needed, from whom>` to the PR body"
        " (`gh api -X PATCH repos/<owner>/<repo>/pulls/<N> -f body=...`), say the same"
        " in your reply, and end the turn. Remove the line when the work resumes."
    )


def decide(event: dict) -> dict | None:
    """The hook's answer: a block, or None to let the turn end."""
    session_id = event.get("session_id")
    if not session_id or event.get("background_tasks") or event.get("session_crons"):
        return None
    open_work = [pr for pr in claimed_prs(session_id) if not BLOCKED.search(pr["body"] or "")]
    if not open_work:
        return None
    return {"decision": "block", "reason": reason(open_work)}


def main() -> int:
    try:
        answer = decide(json.load(sys.stdin))
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"claim_stop_guard: not checked: {exc}", file=sys.stderr)
        return 0
    if answer:
        print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main())
