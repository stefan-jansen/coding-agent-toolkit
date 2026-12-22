"""The macOS window: a floating panel that stays above other windows, on every Space.

What it lists and what a click changes is in board.py; ui.py is the same window for Linux.
"""

import threading
import time
from pathlib import Path

import objc
import Quartz  # noqa: F401  teaches PyObjC the type of a layer's color
from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSBackingStoreBuffered,
    NSColor,
    NSFloatingWindowLevel,
    NSFont,
    NSLineBreakByTruncatingTail,
    NSLineBreakByWordWrapping,
    NSPanel,
    NSScreen,
    NSScrollView,
    NSTextField,
    NSTrackingActiveAlways,
    NSTrackingArea,
    NSTrackingInVisibleRect,
    NSTrackingMouseEnteredAndExited,
    NSView,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskNonactivatingPanel,
)
from Foundation import NSMakeRect, NSTimer
from PyObjCTools import AppHelper

from agent_widget import waiting
from agent_widget.board import REFRESH_SECONDS, Board, Line, details
from agent_widget.waiting import BLOCKED, Row, save_state

WIDTH = 400
COLLAPSED_WIDTH = 220
LIST_MAX = 620
PAD = 14
SMALL = 11.5
DRAG_THRESHOLD = 4


def color(red: int, green: int, blue: int, alpha: float = 1.0):
    return NSColor.colorWithSRGBRed_green_blue_alpha_(red / 255, green / 255, blue / 255, alpha)


BACKGROUND = color(22, 22, 26, 0.94)
TEXT = color(236, 236, 241)
DIM = color(154, 154, 165)
BLUE = color(138, 180, 248)
ORANGE = color(245, 165, 36)
HOVER = color(255, 255, 255, 0.07)
CLEAR = NSColor.clearColor()


class Flipped(NSView):
    def isFlipped(self):  # y grows downwards, as the list does
        return True


class Clickable(Flipped):
    """Drags the window when the pointer moves, and calls on_click when it does not."""

    on_click = None
    hovers = False
    _press = None

    def acceptsFirstMouse_(self, _event):
        return True

    def hitTest_(self, point):  # a label inside belongs to the row; a button inside does not
        hit = objc.super(Clickable, self).hitTest_(point)
        return self if isinstance(hit, NSTextField) else hit

    def mouseDown_(self, event):
        self._press = event.locationInWindow()

    def mouseDragged_(self, event):
        if self._press is None:
            return
        at = event.locationInWindow()
        if max(abs(at.x - self._press.x), abs(at.y - self._press.y)) > DRAG_THRESHOLD:
            self._press = None
            self.window().performWindowDragWithEvent_(event)

    def mouseUp_(self, _event):
        pressed, self._press = self._press is not None, None
        if pressed and self.on_click:
            self.on_click()

    def updateTrackingAreas(self):
        objc.super(Clickable, self).updateTrackingAreas()
        if self.hovers and not self.trackingAreas():
            options = (
                NSTrackingMouseEnteredAndExited | NSTrackingActiveAlways | NSTrackingInVisibleRect
            )
            self.addTrackingArea_(
                NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
                    self.bounds(), options, self, None
                )
            )

    def mouseEntered_(self, _event):
        self.layer().setBackgroundColor_(HOVER.CGColor())

    def mouseExited_(self, _event):
        self.layer().setBackgroundColor_(CLEAR.CGColor())


def label(text: str, ink=TEXT, size: float = SMALL, bold: bool = False, lines: int = 1):
    field = NSTextField.labelWithString_(text)
    field.setFont_(NSFont.boldSystemFontOfSize_(size) if bold else NSFont.systemFontOfSize_(size))
    field.setTextColor_(ink)
    field.setMaximumNumberOfLines_(lines)
    field.setLineBreakMode_(
        NSLineBreakByTruncatingTail if lines == 1 else NSLineBreakByWordWrapping
    )
    field.cell().setTruncatesLastVisibleLine_(True)
    return field


def size_of(field, width: float = 10_000) -> tuple[float, float]:
    size = field.cell().cellSizeForBounds_(NSMakeRect(0, 0, width, 10_000))
    return min(size.width, width), size.height


def clickable(width: float, height: float, on_click, hovers: bool = True):
    view = Clickable.alloc().initWithFrame_(NSMakeRect(0, 0, width, height))
    view.on_click, view.hovers = on_click, hovers
    view.setWantsLayer_(True)
    view.layer().setCornerRadius_(6)
    return view


def button(sign: str, tooltip: str, on_click):
    view = clickable(18, 18, on_click)
    text = label(sign, DIM, 13)
    width, height = size_of(text)
    text.setFrame_(NSMakeRect((18 - width) / 2, (18 - height) / 2, width, height))
    view.addSubview_(text)
    view.setToolTip_(tooltip)
    return view


class AgentPanel(NSPanel):
    def canBecomeKeyWindow(self):  # the keyboard stays with the terminal
        return False


class Widget:
    def __init__(self, state_path: Path | None = None) -> None:
        self.board = Board(state_path or waiting.default_path())
        self._shown: tuple | None = None
        style = NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        self.panel = AgentPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, WIDTH, 60), style, NSBackingStoreBuffered, False
        )
        self.panel.setLevel_(NSFloatingWindowLevel)
        self.panel.setHidesOnDeactivate_(False)
        self.panel.setCollectionBehavior_(
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorFullScreenAuxiliary
        )
        self.panel.setOpaque_(False)
        self.panel.setBackgroundColor_(CLEAR)
        self.panel.setHasShadow_(True)
        self.card = clickable(WIDTH, 60, None, hovers=False)
        self.card.layer().setBackgroundColor_(BACKGROUND.CGColor())
        self.card.layer().setCornerRadius_(10)
        self.panel.setContentView_(self.card)
        self._place()
        self.render()

    def start(self) -> None:
        self.panel.orderFrontRegardless()
        self.refresh()
        self._timer = NSTimer.scheduledTimerWithTimeInterval_repeats_block_(
            REFRESH_SECONDS, True, lambda _timer: self.refresh()
        )

    # Data ----------------------------------------------------------------

    def refresh(self) -> None:
        if self._corner() != (self.board.state.x, self.board.state.y):  # dragged
            self.save()
        for host in self.board.due():
            self._in_background(
                lambda host=host: waiting.fetch(host),
                lambda rows, error, host=host: self._fetched(host, rows, error),
            )

    def _in_background(self, work, done) -> None:
        def run() -> None:
            result = error = None
            try:
                result = work()
            except Exception as caught:  # shown in the window: a frozen list must not look current
                error = str(caught) or type(caught).__name__
            AppHelper.callAfter(done, result, error)

        threading.Thread(target=run, daemon=True).start()

    def _fetched(self, host: str, rows: list[Row] | None, error: str | None) -> None:
        self.board.fetched(host, rows, error)
        self.render()

    # View ----------------------------------------------------------------

    def render(self) -> None:
        now, collapsed = time.time(), self.board.state.collapsed
        title, entries = self.board.content(now) if self.board.loaded else ("Reading sessions", [])
        content = (title, entries, self.board.problems, collapsed, int(now // 60))
        if content == self._shown:  # rebuilding would drop the pointer's hover and a tooltip
            return
        self._shown = content
        for view in list(self.card.subviews()):
            view.removeFromSuperview()
        width = COLLAPSED_WIDTH if collapsed else WIDTH
        y = self._header(title, width)
        if self.board.problems:
            text = label(self.board.problems, ORANGE, lines=4)
            text.setToolTip_(self.board.problems)
            height = min(size_of(text, width - 2 * PAD)[1], 4 * 15)
            text.setFrame_(NSMakeRect(PAD, y, width - 2 * PAD, height))
            self.card.addSubview_(text)
            y += height + 6
        if entries and not collapsed:
            y += self._list(entries, y, now)
        self._resize(width, y + 8)

    def _header(self, title: str, width: float) -> float:
        text = label(title, size=13, bold=True)
        text.setFrame_(NSMakeRect(PAD, 11, width - 2 * PAD - 44, 18))
        self.card.addSubview_(text)
        folded = self.board.state.collapsed
        fold = button("⌄" if folded else "⌃", "Expand" if folded else "Collapse", self._fold)
        close = button("×", "Quit", self.quit)
        fold.setFrameOrigin_((width - PAD - 40, 11))
        close.setFrameOrigin_((width - PAD - 18, 11))
        self.card.addSubview_(fold)
        self.card.addSubview_(close)
        return 36

    def _list(self, entries: list[Row | Line], top: float, now: float) -> float:
        rows, height = Flipped.alloc().init(), 0.0
        for entry in entries:
            view = self._line(entry) if isinstance(entry, Line) else self._row(entry, now)
            view.setFrameOrigin_((8, height))
            rows.addSubview_(view)
            height += view.frame().size.height + 2
        rows.setFrame_(NSMakeRect(0, 0, WIDTH, height))
        visible = min(height, LIST_MAX)
        scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(0, top, WIDTH, visible))
        scroll.setDrawsBackground_(False)
        scroll.setHasVerticalScroller_(height > visible)
        scroll.setDocumentView_(rows)
        self.card.addSubview_(scroll)
        return visible

    def _line(self, line: Line):
        view = clickable(WIDTH - 16, 21, lambda: self._press(line))
        text = label(line.text, DIM)
        text.setFrame_(NSMakeRect(6, 3, WIDTH - 28, 15))
        view.addSubview_(text)
        return view

    def _row(self, row: Row, now: float):
        inner, y = WIDTH - 28, 4
        accent = ORANGE if row.kind in BLOCKED else BLUE
        view = clickable(WIDTH - 16, 0, lambda: self._open(row))
        right = inner
        if not self.board.is_dismissed(row):
            dismiss = button("×", "Dismiss without opening", lambda: self._dismiss(row))
            dismiss.setFrameOrigin_((right - 12, y - 1))
            view.addSubview_(dismiss)
            right -= 20
        wait = label(waiting.waited(now - row.since), ORANGE if row.kind in BLOCKED else DIM)
        wait_width = size_of(wait)[0]
        wait.setFrame_(NSMakeRect(6 + right - wait_width, y, wait_width, 15))
        place = label(row.place, accent, bold=True)
        place_width = min(size_of(place)[0], right - wait_width - 12)
        place.setFrame_(NSMakeRect(6, y, place_width, 15))
        name = label(row.name, DIM)
        name.setFrame_(
            NSMakeRect(12 + place_width, y, max(0, right - wait_width - place_width - 14), 15)
        )
        y += 18
        ask = label(row.ask, lines=2)
        ask_height = min(size_of(ask, inner)[1], 2 * 15)
        ask.setFrame_(NSMakeRect(6, y, inner, ask_height))
        y += ask_height + 1
        parts = [wait, place, name, ask]
        if row.more:
            more = label(f"and {row.more} more", DIM)
            more.setFrame_(NSMakeRect(6, y, inner, 15))
            y += 15
            parts.append(more)
        for part in parts:
            view.addSubview_(part)
        view.setFrameSize_((WIDTH - 16, y + 4))
        view.setToolTip_(details(row))
        return view

    # The top left corner stays where it is; macOS measures from the bottom.

    def _resize(self, width: float, height: float) -> None:
        frame = self.panel.frame()
        top = frame.origin.y + frame.size.height
        self.panel.setFrame_display_(NSMakeRect(frame.origin.x, top - height, width, height), True)
        self.panel.invalidateShadow()

    def _place(self) -> None:
        state = self.board.state
        if state.x is not None and state.y is not None:
            for screen in NSScreen.screens():
                area = screen.frame()
                if (
                    area.origin.x <= state.x < area.origin.x + area.size.width
                    and area.origin.y < state.y <= area.origin.y + area.size.height
                ):
                    self.panel.setFrameTopLeftPoint_((state.x, state.y))
                    return
        if screens := NSScreen.screens():
            area = screens[0].visibleFrame()
            right, top = area.origin.x + area.size.width, area.origin.y + area.size.height
            self.panel.setFrameTopLeftPoint_((right - WIDTH - 24, top - 24))

    def _corner(self) -> tuple[int, int]:
        """The top left corner, in the coordinates of macOS."""
        frame = self.panel.frame()
        return int(frame.origin.x), int(frame.origin.y + frame.size.height)

    def save(self) -> None:
        self.board.state.x, self.board.state.y = self._corner()
        save_state(self.board.state, self.board.path)

    # Actions -------------------------------------------------------------

    def _press(self, line: Line) -> None:
        self.board.press(line)
        self.render()
        self.refresh()
        self.save()

    def _open(self, row: Row) -> None:
        def done(_result, error: str | None) -> None:
            self.board.opened(row, error)
            self.render()
            self.save()

        self._in_background(lambda: waiting.jump(row), done)

    def _dismiss(self, row: Row) -> None:
        self.board.dismiss(row)
        self.render()
        self.save()

    def _fold(self) -> None:
        self.board.state.collapsed = not self.board.state.collapsed
        self.render()
        self.save()

    def quit(self) -> None:
        self.save()
        AppHelper.stopEventLoop()


def run() -> int:
    NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    widget = Widget()
    widget.start()
    AppHelper.runEventLoop(installInterrupt=True)
    return 0
