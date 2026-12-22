"""The list of agent sessions that wait for you.

    1 blocked, 2 waiting                                  [v] [x]
    website  checkout redesign                        2h  [x]
    Which of the two layouts should I keep?
    and 1 more
    ...
    > Over a day (4)
    > Finished, nothing asked (7)
    > Dismissed (2)
    Show sessions on laptop

Collapsed: the counts on one line. Clicking a row shows its tmux pane in the terminal and
dismisses it; the x on a row dismisses it without leaving the current pane.
"""

import threading
import time
from pathlib import Path

from agent_widget.window import FloatingWindow, icon_button, make_label  # isort: skip
from gi.repository import GLib, Gtk, Pango

from agent_widget import waiting
from agent_widget.board import REFRESH_SECONDS, Board, Line, details
from agent_widget.waiting import BLOCKED, Row

WIDTH = 400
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


class AgentWindow(FloatingWindow):
    def __init__(self, app: Gtk.Application, state_path: Path | None = None) -> None:
        self.board = Board(state_path or waiting.default_path())
        state, path = self.board.state, self.board.path
        super().__init__(app, "Agents", "utilities-terminal", CSS, WIDTH, state, path)
        # A click must leave the keyboard with the terminal it leads to.
        self.set_accept_focus(False)
        self._shown: tuple | None = None
        self._build()
        self._apply_collapsed()
        self._restore_position()
        self._refresh()
        self._timer = GLib.timeout_add_seconds(REFRESH_SECONDS, self._refresh)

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

    def _refresh(self) -> bool:
        for host in self.board.due():
            self._in_background(
                lambda host=host: waiting.fetch(host),
                lambda rows, error, host=host: self._fetched(host, rows, error),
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
        self.board.fetched(host, rows, error)
        self._render()
        return False

    # View ----------------------------------------------------------------

    def _render(self) -> None:
        self._problem.set_text(self.board.problems)
        self._problem.set_tooltip_text(self.board.problems or None)
        self._problem.set_visible(bool(self.board.problems))
        if not self.board.loaded:
            return
        now = time.time()
        title, entries = self.board.content(now)
        self._title.set_text(title)
        content = (entries, int(now // 60))
        if content == self._shown:  # rebuilding would drop the pointer's hover and a tooltip
            return
        self._shown = content
        for child in self._list.get_children():
            child.destroy()
        for entry in entries:
            widget = self._line(entry) if isinstance(entry, Line) else self._row(entry, now)
            self._list.pack_start(widget, False, False, 0)
        self._list.show_all()
        self.resize(1, 1)

    def _line(self, line: Line) -> Gtk.Widget:
        box = Gtk.EventBox()
        box.line = line
        box.get_style_context().add_class("group")
        text = make_label()
        text.set_text(line.text)
        box.add(text)
        return box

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
        if not self.board.is_dismissed(row):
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
        box.set_tooltip_text(details(row))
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
            if line := getattr(widget, "line", None):
                self.board.press(line)
                self._render()
                self._refresh()
                self._schedule_save()
                return True
            widget = widget.get_parent()
        return False

    def _open(self, row: Row) -> None:
        def done(_result, error: str | None) -> bool:
            self.board.opened(row, error)
            self._render()
            self._schedule_save()
            return False

        self._in_background(lambda: waiting.jump(row), done)

    def _dismiss(self, row: Row) -> None:
        self.board.dismiss(row)
        self._render()
        self._schedule_save()

    def _on_destroy(self, widget) -> None:
        GLib.source_remove(self._timer)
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
