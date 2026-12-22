"""What the widget lists: the waiting sessions, grouped, less the ones you dismissed.

sessions.py decides which sessions wait and what they ask. A dismissal names one question of one
session, so the row returns when the session asks something else, or asks the same again after you
have typed to it.
"""

import json
import subprocess
import sys
from dataclasses import dataclass, field, fields
from pathlib import Path

from agent_widget import sessions
from agent_widget.state import WindowState, config_path, is_number, load
from agent_widget.state import save as save_state  # noqa: F401

TIMEOUT = 20
OLD_SECONDS = 24 * 3600
FORGET_SECONDS = 14 * 24 * 3600
BLOCKED = ("dialog", "error")


@dataclass
class AgentState(WindowState):
    dismissed: dict[str, float] = field(default_factory=dict)
    shown_hosts: list[str] = field(default_factory=list)  # machines switched on in the window

    @classmethod
    def valid(cls, name: str, value) -> bool:
        if name == "dismissed":
            return isinstance(value, dict) and all(map(is_number, value.values()))
        if name == "shown_hosts":
            return isinstance(value, list) and all(isinstance(h, str) for h in value)
        return super().valid(name, value)


def load_state(path: Path | None = None) -> AgentState:
    return load(AgentState, path or default_path())


def default_path() -> Path:
    return config_path("agent-widget")


@dataclass(frozen=True)
class Row:
    pane: str
    session: str
    target: str
    name: str
    kind: str  # dialog, error, question or finished
    ask: str
    items: tuple[str, ...]
    since: float
    prompted: float  # when you last typed to the session, 0 if unknown
    key: str
    host: str = ""  # empty for this machine

    @property
    def place(self) -> str:
        return f"{self.host}/{self.session}" if self.host else self.session

    @property
    def more(self) -> int:
        return len(self.items) - 1


@dataclass(frozen=True)
class Groups:
    now: list[Row]
    older: list[Row]
    finished: list[Row]
    dismissed: list[Row]


def hosts() -> list[str]:
    """The other machines that can be listed."""
    return list(dict.fromkeys(sessions.config()["hosts"]))


def parse(text: str, host: str = "") -> list[Row]:
    names = {f.name for f in fields(Row)}
    rows = [{k: v for k, v in r.items() if k in names} for r in json.loads(text)]
    return [Row(**{**r, "items": tuple(r["items"]), "host": host}) for r in rows]


def read_sessions(*args: str) -> str:
    """Run sessions.py; RuntimeError with its message when it fails."""
    try:
        done = subprocess.run(
            [sys.executable, sessions.__file__, *args],
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(str(error)) from error
    if done.returncode:
        raise RuntimeError((done.stderr.strip().splitlines() or ["sessions.py failed"])[-1])
    return done.stdout


def on(host: str) -> tuple[str, ...]:
    return ("--host", host) if host else ()


def fetch(host: str = "") -> list[Row]:
    return parse(read_sessions("waiting", "--json", *on(host)), host)


def jump(row: Row) -> None:
    read_sessions("jump", row.pane, *on(row.host))


def group(rows: list[Row], dismissed: dict[str, float], now: float) -> Groups:
    """Blocked sessions first, since they do nothing until answered; then the longest wait."""
    out = Groups([], [], [], [])
    for row in sorted(rows, key=lambda r: (r.kind not in BLOCKED, r.since)):
        if row.key in dismissed and row.prompted <= dismissed[row.key]:
            out.dismissed.append(row)
        elif row.kind == "finished":
            out.finished.append(row)
        elif now - row.since > OLD_SECONDS:
            out.older.append(row)
        else:
            out.now.append(row)
    out.finished.reverse()
    return out


def forget_old(dismissed: dict[str, float], rows: list[Row], now: float) -> dict[str, float]:
    """Drop dismissals of sessions that are gone and long past, so the file stays small."""
    listed = {r.key for r in rows}
    return {k: t for k, t in dismissed.items() if k in listed or now - t < FORGET_SECONDS}


def waited(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    if minutes < 60:
        return f"{minutes}m"
    return f"{minutes // 60}h" if minutes < 48 * 60 else f"{minutes // 1440}d"
