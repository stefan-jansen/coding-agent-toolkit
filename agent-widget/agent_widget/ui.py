"""The list of agent sessions that wait for you.

    1 blocked, 2 waiting                                  [v] [x]
    website  checkout redesign                        2h  [x]
    Which of the two layouts should I keep?
    and 1 more
    ...
    > Over a day (4)
    > Finished, nothing asked (7)
    > Dismissed (2)

Collapsed: the counts on one line. Clicking a row shows its tmux pane in the terminal and
dismisses it; the x on a row dismisses it without leaving the current pane.
"""

import threading
import time
from pathlib import Path

from agent_widget.window import FloatingWindow, icon_button, make_label  # isort: skip
from gi.repository import GLib, Gtk, Pango

from agent_widget import waiting
from agent_widget.waiting import BLOCKED, Row

WIDTH = 400
REFRESH_SECONDS = 5
REMOTE_REFRESH_SECONDS = 15
UNREACHABLE_SECONDS = 60  # then a machine's rows go: nothing on it can be opened
LIST_MAX = 620
ASK_CHARS = 48

CSS = b"""
.card { padding: 8px 8px; }
.title { padding-left: 6px; font-weight: bold; }
.session { font-weight: bold; font-size: 0.9em; color: #8ab4f8; }
.blocked .session, .blocked .wait { color: #f5a524; }
.group { padding: 3px 6px; color: #9a9aa5; font-size: 0.85em; }
.group:hover { background-color: rgba(255, 255, 255, 0.07); border-radius: 6px; }
"""


def summary(groups: waiting.Groups) -> str:
    open_rows = groups.now + groups.older
    blocked = sum(r.kind in BLOCKED for r in open_rows)
    parts = [f"{blocked} blocked"] if blocked else []
    if asking := len(open_rows) - blocked:
        parts.append(f"{asking} waiting")
    return ", ".join(parts) or "Nothing waits for you"


class AgentWindow(FloatingWindow):
    def __init__(self, app: Gtk.Application, state_path: Path | None = None) -> None:
        path = state_path or waiting.default_path()
        super().__init__(
            app, "Agents", "utilities-terminal", CSS, WIDTH, waiting.load_state(path), path
        )
        # A click must leave the keyboard with the terminal it leads to.
        self.set_accept_focus(False)
        self._found: dict[str, list[Row]] = {}  # by machine; "" is this one
        self._errors: dict[str, str] = {}
        self._reached: dict[str, float] = {}
        self._open_error = ""
        self._shown: tuple | None = None
        self._open_groups: set[str] = set()
        self._busy: set[str] = set()
        self._build()
        self._apply_collapsed()
        self._restore_position()
        self._timers = []
        try:
            hosts = waiting.hosts()
        except RuntimeError as error:
            hosts, self._errors["config"] = [], str(error)
        for host in ("", *hosts):
            self._refresh(host)
            seconds = REMOTE_REFRESH_SECONDS if host else REFRESH_SECONDS
            self._timers.append(GLib.timeout_add_seconds(seconds, self._refresh, host))

    def _build(self) -> None:
        self._card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._card.get_style_context().add_class("card")
        self.add(self._card)
        header = Gtk.Box(spacing=6)
        self._title = make_label(("title",))
        self._title.set_text("Reading sessions")
        header.pack_start(self._title, True, True, 0)
        header.pack_end(icon_button("window-close-symbolic", "Quit", self.close), False, False, 0)
        self._fold = icon_button("pan-up-symbolic", "Collapse", self._toggle_collapsed)
        header.pack_end(self._fold, False, False, 0)
        self._card.pack_start(header, False, False, 0)
        self._problem = make_label(("status",))
        self._card.pack_start(self._problem, False, False, 0)
        self._list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self._scroll = Gtk.ScrolledWindow()
        self._scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._scroll.set_propagate_natural_height(True)
        self._scroll.set_max_content_height(LIST_MAX)
        self._scroll.add(self._list)
        self._card.pack_start(self._scroll, False, False, 0)
        self._card.show_all()
        self._problem.set_no_show_all(True)
        self._problem.hide()

    # Data ----------------------------------------------------------------

    @property
    def _rows(self) -> list[Row]:
        return [row for rows in self._found.values() for row in rows]

    def _refresh(self, host: str = "") -> bool:
        if host not in self._busy:
            self._busy.add(host)
            self._in_background(
                lambda: waiting.fetch(host), lambda rows, error: self._fetched(host, rows, error)
            )
        return True

    def _in_background(self, work, done) -> None:
        def run() -> None:
            result = error = None
            try:
                result = work()
            except Exception as caught:  # shown in the window: a frozen list must not look current
                error = str(caught) or type(caught).__name__
            GLib.idle_add(done, result, error)

        threading.Thread(target=run, daemon=True).start()

    def _fetched(self, host: str, rows: list[Row] | None, error: str | None) -> bool:
        self._busy.discard(host)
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
            self._open_error = ""
        self._show_problems()
        if self._found:
            self._render()
        return False

    def _show_problems(self) -> None:
        text = "\n".join(filter(None, [self._open_error, *self._errors.values()]))
        self._problem.set_text(text)
        self._problem.set_tooltip_text(text or None)
        self._problem.set_visible(bool(text))

    # View ----------------------------------------------------------------

    def _render(self) -> None:
        now = time.time()
        groups = waiting.group(self._rows, self.state.dismissed, now)
        self._title.set_text(summary(groups))
        content = (groups, frozenset(self._open_groups), int(now // 60))
        if content == self._shown:  # rebuilding would drop the pointer's hover and a tooltip
            return
        self._shown = content
        for child in self._list.get_children():
            child.destroy()
        for row in groups.now:
            self._list.pack_start(self._row(row, now), False, False, 0)
        for title, rows in (
            ("Over a day", groups.older),
            ("Finished, nothing asked", groups.finished),
            ("Dismissed", groups.dismissed),
        ):
            if rows:
                self._list.pack_start(self._group_header(title, len(rows)), False, False, 0)
                if title in self._open_groups:
                    for row in rows:
                        self._list.pack_start(self._row(row, now), False, False, 0)
        self._list.show_all()
        self.resize(1, 1)

    def _group_header(self, title: str, count: int) -> Gtk.Widget:
        header = Gtk.EventBox()
        header.group = title
        header.get_style_context().add_class("group")
        text = make_label()
        text.set_text(f"{'▾' if title in self._open_groups else '▸'} {title} ({count})")
        header.add(text)
        return header

    def _row(self, row: Row, now: float) -> Gtk.Widget:
        top = Gtk.Box(spacing=6)
        session = make_label(("session",), ellipsize=False)
        session.set_text(row.place)
        name = make_label(("dim", "small"))
        name.set_text(row.name)
        wait = make_label(("dim", "small", "wait"), ellipsize=False)
        wait.set_text(waiting.waited(now - row.since))
        top.pack_start(session, False, False, 0)
        top.pack_start(name, True, True, 0)
        if row.key not in {r.key for r in self._shown[0].dismissed}:
            dismiss = icon_button(
                "window-close-symbolic", "Dismiss without opening", lambda: self._dismiss(row)
            )
            top.pack_end(dismiss, False, False, 0)
        top.pack_end(wait, False, False, 0)
        ask = make_label(("small",))
        ask.set_line_wrap(True)
        ask.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        ask.set_lines(2)
        ask.set_max_width_chars(ASK_CHARS)  # else the height is reserved for one-character lines
        ask.set_text(row.ask)
        lines = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        lines.get_style_context().add_class("row")
        if row.kind in BLOCKED:
            lines.get_style_context().add_class("blocked")
        lines.pack_start(top, False, False, 0)
        lines.pack_start(ask, False, False, 0)
        if row.more:
            more = make_label(("dim", "small"))
            more.set_text(f"and {row.more} more")
            lines.pack_start(more, False, False, 0)
        box = Gtk.EventBox()
        box.add(lines)
        box.row = row
        items = "\n".join(f"- {i}" for i in row.items) if row.more else row.items[0]
        box.set_tooltip_text(f"{row.place} {row.target}  {row.name}\n\n{items}")
        return box

    def _apply_collapsed(self) -> None:
        self._scroll.set_visible(not self.state.collapsed)
        icon = "pan-down-symbolic" if self.state.collapsed else "pan-up-symbolic"
        self._fold.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
        self._fold.set_tooltip_text("Expand" if self.state.collapsed else "Collapse")
        self.set_size_request(220 if self.state.collapsed else WIDTH, -1)
        self.resize(1, 1)

    def _toggle_collapsed(self) -> None:
        self.state.collapsed = not self.state.collapsed
        self._apply_collapsed()
        self._schedule_save()

    # Actions -------------------------------------------------------------

    def clicked(self, event) -> bool:
        widget = Gtk.get_event_widget(event)
        while widget is not None and widget is not self:
            if row := getattr(widget, "row", None):
                self._open(row)
                return True
            if title := getattr(widget, "group", None):
                self._open_groups ^= {title}
                self._render()
                return True
            widget = widget.get_parent()
        return False

    def _open(self, row: Row) -> None:
        def done(_result, error: str | None) -> bool:
            if error:
                self._open_error = f"Could not open {row.target}: {error}"
                self._show_problems()
            else:
                self._dismiss(row)
            return False

        self._in_background(lambda: waiting.jump(row), done)

    def _dismiss(self, row: Row) -> None:
        now = time.time()
        self.state.dismissed = waiting.forget_old(self.state.dismissed, self._rows, now)
        self.state.dismissed[row.key] = now
        self._render()
        self._schedule_save()

    def _on_destroy(self, widget) -> None:
        for timer in self._timers:
            GLib.source_remove(timer)
        super()._on_destroy(widget)


class AgentApp(Gtk.Application):
    """Single instance: launching again raises the running widget."""

    def __init__(self) -> None:
        super().__init__(application_id="io.github.stefanjansen.AgentWidget")
        self.window: AgentWindow | None = None

    def do_activate(self) -> None:
        if self.window is None:
            self.window = AgentWindow(self)
        self.window.present()
