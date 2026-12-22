"""What the window shows and what a click changes, for the GTK and the macOS window alike.

A machine from the config file is asked only while it is switched on, and the choice is
remembered. When it stops answering, its rows stay for a minute and then go, since nothing on it
can be opened. The rows of this machine never depend on another one.
"""

import time
from dataclasses import dataclass
from pathlib import Path

from agent_widget import waiting
from agent_widget.waiting import BLOCKED, Row

REFRESH_SECONDS = 5
REMOTE_REFRESH_SECONDS = 15
UNREACHABLE_SECONDS = 60


@dataclass(frozen=True)
class Line:
    """A line to click below the open questions: a folded group, or a machine to switch."""

    text: str
    group: str = ""
    host: str = ""


def summary(groups: waiting.Groups) -> str:
    open_rows = groups.now + groups.older
    blocked = sum(r.kind in BLOCKED for r in open_rows)
    parts = [f"{blocked} blocked"] if blocked else []
    if asking := len(open_rows) - blocked:
        parts.append(f"{asking} waiting")
    return ", ".join(parts) or "Nothing waits for you"


def details(row: Row) -> str:
    items = "\n".join(f"- {i}" for i in row.items) if row.more else row.items[0]
    return f"{row.place} {row.target}  {row.name}\n\n{items}"


class Board:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.state = waiting.load_state(path)
        self.open_error = ""
        self._found: dict[str, list[Row]] = {}  # by machine; "" is this one
        self._errors: dict[str, str] = {}
        self._reached: dict[str, float] = {}
        self._open_groups: set[str] = set()
        self._busy: set[str] = set()
        self._asked: dict[str, float] = {}
        try:
            self.hosts = waiting.hosts()
        except RuntimeError as error:
            self.hosts, self._errors["config"] = [], str(error)

    # Reading sessions ----------------------------------------------------

    def due(self) -> list[str]:
        """The machines to ask now; call it every REFRESH_SECONDS and fetch each one returned."""
        now, out = time.monotonic(), []
        for host in ("", *(h for h in self.hosts if h in self.state.shown_hosts)):
            wait = REMOTE_REFRESH_SECONDS if host else 0
            if host not in self._busy and now - self._asked.get(host, -wait) >= wait:
                self._busy.add(host)
                self._asked[host] = now
                out.append(host)
        return out

    def fetched(self, host: str, rows: list[Row] | None, error: str | None) -> None:
        self._busy.discard(host)
        if host and host not in self.state.shown_hosts:  # switched off while it was asked
            return
        self._errors.pop(host, None)
        now = time.monotonic()
        if rows is not None:
            self._found[host], self._reached[host] = rows, now
        elif not host:
            self._errors[host] = f"Not updating: {error}"
        elif now - self._reached.get(host, -UNREACHABLE_SECONDS) >= UNREACHABLE_SECONDS:
            self._found.pop(host, None)
            self._errors[host] = f"Sessions not listed. {error}"
        if not host:
            self.open_error = ""

    # What to show --------------------------------------------------------

    @property
    def loaded(self) -> bool:
        return bool(self._found)

    @property
    def problems(self) -> str:
        return "\n".join(filter(None, [self.open_error, *self._errors.values()]))

    def content(self, now: float) -> tuple[str, list[Row | Line]]:
        """The title, and the rows and lines from top to bottom."""
        rows = [row for found in self._found.values() for row in found]
        groups = waiting.group(rows, self.state.dismissed, now)
        out: list[Row | Line] = list(groups.now)
        for title, members in (
            ("Over a day", groups.older),
            ("Finished, nothing asked", groups.finished),
            ("Dismissed", groups.dismissed),
        ):
            if members:
                is_open = title in self._open_groups
                out.append(Line(f"{'▾' if is_open else '▸'} {title} ({len(members)})", title))
                out += members if is_open else []
        for host in self.hosts:
            shown = host in self.state.shown_hosts
            out.append(Line(f"{'Hide' if shown else 'Show'} sessions on {host}", host=host))
        return summary(groups), out

    def is_dismissed(self, row: Row) -> bool:
        return row.prompted <= self.state.dismissed.get(row.key, -1)

    # What a click changes ------------------------------------------------

    def press(self, line: Line) -> None:
        if line.group:
            self._open_groups ^= {line.group}
        elif line.host in self.state.shown_hosts:
            self.state.shown_hosts.remove(line.host)
            for known in (self._found, self._errors, self._reached, self._asked):
                known.pop(line.host, None)
        else:
            self.state.shown_hosts.append(line.host)

    def dismiss(self, row: Row) -> None:
        now = time.time()
        rows = [r for found in self._found.values() for r in found]
        self.state.dismissed = waiting.forget_old(self.state.dismissed, rows, now)
        self.state.dismissed[row.key] = now

    def opened(self, row: Row, error: str | None) -> None:
        if error:
            self.open_error = f"Could not open {row.target}: {error}"
        else:
            self.dismiss(row)
