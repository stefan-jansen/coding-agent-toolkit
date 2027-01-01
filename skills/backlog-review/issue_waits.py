"""The line `Waits for: <what>` in the text of an issue.

It holds an issue for what no "blocked by" link can name: a person, an event or a
date. With a date at its end, `Waits for: the review, 2027-01-08`, it holds the issue
through that day. It counts at the beginning of a line, outside of fenced code and
comments. So a line that Markdown would attach to what surrounds it also counts: directly
after a quotation or list item, in raw HTML, in a code span over two lines, or in a table
without outer bars. The reason is shown with the held issue.
"""

from __future__ import annotations

import re
from datetime import date

WAITS = re.compile(r"(?:Waits for:|\*\*Waits for:\*\*)\s*(\S.*)", re.I)
UNTIL = re.compile(r"(?<![\w-])(\d{4}-\d\d-\d\d)$")
# A fence that is never closed runs to the end of the text. Code within a line is matched so
# that a `<!--` in it opens no comment.
HIDDEN = re.compile(
    r"^[ \t]*(([`~])\2{2,})(?!\2)[^`\n]*$(?:.*?^[ \t]*\1\2*[ \t]*$|.*)|<!--.*?-->|(`[^`\n]+`)",
    re.M | re.S,
)


def waits(text: str) -> list[tuple[int, str]]:
    """(line number from 0, what) of every such line, also of one whose date has passed."""
    shown = HIDDEN.sub(lambda m: m[3] or "\n" * m[0].count("\n"), text.replace("\r\n", "\n"))
    found = ((n, WAITS.match(line)) for n, line in enumerate(shown.split("\n")))
    return [(n, m[1].rstrip(" .")) for n, m in found if m]


def passed(what: str) -> bool:
    """Whether the date at the end of a wait is over. One that is no day of the calendar
    never is, so that the wait stays in sight."""
    day = UNTIL.search(what)
    try:
        return bool(day) and date.fromisoformat(day[1]) < date.today()
    except ValueError:
        return False


def awaited(body: str | None) -> str:
    """What the issue still waits for, "" when nothing holds it."""
    whats = (what for _, what in waits(body or ""))
    return " and ".join(w for w in whats if w and w.lower() != "none" and not passed(w))
