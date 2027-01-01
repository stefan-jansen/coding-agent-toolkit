"""The line `Waits for: <what>` in the text of an issue.

It holds an issue for what no "blocked by" link can name: a person, an event or a
date. With a date at its end, `Waits for: the review, 2027-01-08`, it holds the issue
through that day. The line stands in a paragraph or heading of the issue itself; in a
quotation, a list, a table, a code block or a comment it is an example and does not count.

Stdlib only, so Markdown is read here as far as that question needs it: CommonMark's
blocks and lazy continuation, tables, code spans, comments, emphasis and links.
"""

from __future__ import annotations

import html
import re
from datetime import date
from typing import NamedTuple

MAY_WAIT = re.compile(r"\bwaits for\b", re.I)  # most issues have no such words and are not parsed
WAITS = re.compile(r"Waits for\s*:\s*(\S.*)", re.I)
UNTIL = re.compile(r"(?<![\w-])(\d{4}-\d\d-\d\d)$")

_QUOTE = re.compile(r" {0,3}> ?")
_FENCE = re.compile(r" {0,3}(`{3,}(?=[^`]*$)|~{3,})")
_HEADING = re.compile(r" {0,3}#{1,6}(?:\s+(.*?))??(?:\s+#+)?\s*$")
_RULE = re.compile(r" {0,3}([-*_]) *(?:\1 *){2,}$")
_UNDERLINE = re.compile(r" {0,3}(?:=+|-+) *$")  # makes the text before it a heading
_ITEM = re.compile(r" {0,3}(?:[-+*]|(\d{1,9})[.)])(?= |$)")
_TABLE_RULE = re.compile(r" {0,3}\|?(?: *:?-+:? *\|)* *(?::?-+:? *)?$")
_CELL_BREAK = re.compile(r"(?<!\\)\|")
_BLOCK_TAGS = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|"
    "dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|"
    "hr|html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|"
    "search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul"
)
_TAG = r"<[A-Za-z][\w-]*(?:\s+[\w:.-]+(?:\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+))?)*\s*/?>"
_ANY_TAG = rf"(?:{_TAG}|</[A-Za-z][\w-]*\s*>)"
_BLANK = re.compile(r"\s*$")
# What opens a block of HTML, and what its last line contains; `_BLANK` ends it before that line.
_HTML = (
    (re.compile(r" {0,3}<!--"), re.compile("-->")),
    (
        re.compile(r" {0,3}<(?:pre|script|style|textarea)(?:\s|>|$)", re.I),
        re.compile(r"</(?:pre|script|style|textarea)>", re.I),
    ),
    (re.compile(rf" {{0,3}}</?(?:{_BLOCK_TAGS})(?:\s|/?>|$)", re.I), _BLANK),
)
_TAG_ALONE = re.compile(rf" {{0,3}}{_ANY_TAG}\s*$")

_INLINE = re.compile(
    r"\\(?P<escaped>[!-/:-@\[-`{-~])"
    r"|(?<!`)(?P<ticks>`+)(?!`)(?P<code>.+?)(?<!`)(?P=ticks)(?!`)"
    r"|(?P<ticks_alone>`+)"
    r"|<!--.*?-->"
    r"|<(?P<address>[A-Za-z][\w+.-]+:[^\s<>]*)>"
    rf"|{_ANY_TAG}",
    re.S,
)
_LINK = re.compile(
    r"(?<!!)\[([^\[\]\n]*)\]\([^()\s]*(?:\([^()\s]*\)[^()\s]*)*(?: +\"[^\"\n]*\")?\)"
)
_EMPHASIS = re.compile(r"(?<![\w*])(\*{1,3}|(?<!_)_{1,3})(?=[^\s*_])(.{1,500}?)(?<=\S)\1(?![\w*])")
_KEPT = re.compile("\x00(\\d+)\x00")
_JOIN = "\x01"  # a line end inside code or a comment: the source goes on, the line does not end


class Wait(NamedTuple):
    what: str
    first: int  # its first and last line in the text, counted from 0
    last: int


def _paragraphs(lines: list[str]) -> list[tuple[int, list[str]]]:
    """The paragraphs and headings outside of every container, each with its first line number."""
    found: list[tuple[int, list[str]]] = []
    containers: list[int] = []  # 0 for a quotation, for a list item the indent of its content
    leaf = ""  # "text", "table", "fence" or "html": what the next line may continue
    ends = _BLANK
    for number, line in enumerate(lines):
        rest, depth = line.expandtabs(4), 0
        for indent in containers:
            quote = None if indent else _QUOTE.match(rest)
            if quote:
                rest = rest[quote.end() :]
            elif indent and (not rest.strip() or rest[:indent].isspace()):
                rest = rest[indent:]
            else:
                break
            depth += 1
        inside = depth == len(containers)
        if inside and leaf in ("fence", "html"):
            if ends.match(rest) if leaf == "fence" or ends is _BLANK else ends.search(rest):
                leaf = ""
            continue
        if not inside and leaf != "text":
            leaf = ""
        while not rest.startswith("    "):  # indented code opens nothing
            opened, width = _container(rest, leaf == "text" and depth == len(containers))
            if opened is None:
                break
            containers[depth:] = [opened]
            depth, leaf, rest = depth + 1, "", rest[width:]
        if not rest.strip():
            leaf = ""
            if depth < len(containers):
                del containers[depth:]
            continue
        block = None if rest.startswith("    ") else _leaf(rest, leaf == "text")
        if leaf == "text" and depth == len(containers) and _UNDERLINE.match(rest):
            leaf = ""
        elif block:
            del containers[depth:]
            leaf, ends = block
            heading = _HEADING.match(rest)
            if heading and not containers:
                found.append((number, [heading[1] or ""]))
        elif leaf == "text":  # also without the marks of the quotation or list that it goes on
            own = not containers
            if depth == len(containers) and _is_table(lines[number - 1], rest):
                leaf = "table"
                if own:
                    found[-1][1].pop()
            elif own:
                found[-1][1].append(rest.strip())
        elif leaf != "table":
            del containers[depth:]
            if not rest.startswith("    "):
                leaf = "text"
                if not containers:
                    found.append((number, [rest.strip()]))
    return found


def _container(rest: str, in_text: bool) -> tuple[int | None, int]:
    """The quotation (0) or list item (its indent) that `rest` opens, and the width of its mark."""
    quote = _QUOTE.match(rest)
    if quote:
        return 0, quote.end()
    item = _ITEM.match(rest)
    if not item or _RULE.match(rest):
        return None, 0
    content = rest[item.end() :]
    if in_text and (not content.strip() or item[1] not in (None, "1")):
        return None, 0
    blanks = len(content) - len(content.lstrip())
    width = item.end() + (blanks if content.strip() and blanks <= 4 else 1)
    return width, width


def _leaf(rest: str, in_text: bool) -> tuple[str, re.Pattern] | None:
    """The block other than text that `rest` opens, and what ends it."""
    fence = _FENCE.match(rest)
    if fence:
        mark = fence[1]
        return "fence", re.compile(rf" {{0,3}}{mark[0]}{{{len(mark)},}}\s*$")
    for opens, ends in _HTML:
        if opens.match(rest):
            return ("" if ends is not _BLANK and ends.search(rest) else "html"), ends
    if not in_text and _TAG_ALONE.match(rest):
        return "html", _BLANK
    if _HEADING.match(rest) or _RULE.match(rest):
        return "", _BLANK
    return None


def _is_table(header: str, rule: str) -> bool:
    def cells(row: str) -> int:
        return len(_CELL_BREAK.split(row.strip().strip("|")))

    return (
        "|" in header
        and "|" in rule
        and bool(_TABLE_RULE.match(rule))
        and cells(header) == cells(rule)
    )


def _plain_lines(text: str) -> list[tuple[str, int, int]]:
    """(text without marks, first, last) of each line of a paragraph. Code keeps its backticks."""
    kept: list[str] = []

    def keep(found: re.Match) -> str:
        literal = found["escaped"] or found["ticks_alone"] or found["address"]
        if found["code"]:
            literal = f"`{found['code']}`".replace("\n", " ")
        joins = _JOIN * found[0].count("\n")
        if literal is None:
            return joins
        kept.append(literal)
        return f"\x00{len(kept) - 1}\x00{joins}"

    out, first = [], 0
    for line in _INLINE.sub(keep, text.replace("\x00", "").replace(_JOIN, "")).split("\n"):
        last = first + line.count(_JOIN)
        line = _LINK.sub(r"\1", line.replace(_JOIN, ""))
        line = html.unescape(_EMPHASIS.sub(r"\2", _EMPHASIS.sub(r"\2", line)))
        out.append((_KEPT.sub(lambda m: kept[int(m[1])], line), first, last))
        first = last + 1
    return out


def waits(body: str | None) -> list[Wait]:
    """Every such line of a text, also one whose date has passed."""
    if not MAY_WAIT.search(body or ""):
        return []
    found = []
    for start, lines in _paragraphs((body or "").replace("\r\n", "\n").split("\n")):
        text = "\n".join(lines)
        for line, first, last in _plain_lines(text) if MAY_WAIT.search(text) else ():
            m = WAITS.match(line.strip())
            if m:
                found.append(Wait(m[1].replace("`", "").rstrip(" ."), start + first, start + last))
    return found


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
    whats = (wait.what for wait in waits(body))
    return " and ".join(w for w in whats if w and w.lower() != "none" and not passed(w))
