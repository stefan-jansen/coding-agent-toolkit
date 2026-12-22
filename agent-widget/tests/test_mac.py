"""The macOS window, driven with mouse events. Runs on macOS with PyObjC, and skips elsewhere."""

import json
import time

import pytest

pytest.importorskip("AppKit")

from agent_widget import mac, waiting  # noqa: E402
from AppKit import NSApplication, NSEvent  # noqa: E402
from Foundation import NSDate, NSRunLoop  # noqa: E402

from tests.test_widget import NOW, record  # noqa: E402

DOWN, UP = 1, 2


def spin(until, seconds=3.0):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.02))
    return until()


def texts(view):
    own = [view.stringValue()] if hasattr(view, "stringValue") else []
    return own + [t for child in view.subviews() for t in texts(child)]


def find(view, text):
    """The innermost clickable view that holds the text."""
    for child in view.subviews():
        if found := find(child, text):
            return found
    return view if isinstance(view, mac.Clickable) and text in " ".join(texts(view)) else None


def click(widget, text):
    view = find(widget.card, text)
    bounds = view.bounds()
    at = view.convertPoint_toView_((bounds.size.width / 2, bounds.size.height / 2), None)
    make = NSEvent.mouseEventWithType_location_modifierFlags_timestamp_windowNumber_context_eventNumber_clickCount_pressure_  # noqa: E501
    for kind in (DOWN, UP):
        number = widget.panel.windowNumber()
        widget.panel.sendEvent_(make(kind, at, 0, 0, number, None, 0, 1, 1.0))


@pytest.fixture
def widget(tmp_path, monkeypatch):
    NSApplication.sharedApplication()
    asked = []

    def fetch(host):
        asked.append(host)
        name = "away" if host else "docs"
        age = time.time() - NOW
        return waiting.parse(json.dumps([dict(record(name), since=NOW + age - 60)]), host)

    opened = []
    monkeypatch.setattr(waiting, "fetch", fetch)
    monkeypatch.setattr(waiting, "hosts", lambda: ["desktop"])
    monkeypatch.setattr(waiting, "jump", lambda row: opened.append((row.host, row.pane)))
    made = mac.Widget(tmp_path / "state.json")
    made.asked, made.opened = asked, opened
    made.start()
    assert spin(lambda: "docs" in texts(made.card))
    yield made
    made._timer.invalidate()
    made.panel.orderOut_(None)


def test_clicking_a_row_opens_its_pane_and_dismisses_it(widget):
    click(widget, "docs work")
    assert spin(lambda: "docs" not in texts(widget.card))
    assert widget.opened == [("", "%docs")]


def test_another_machine_is_listed_after_a_click_on_its_line(widget):
    assert widget.asked == [""]
    click(widget, "Show sessions on desktop")
    assert spin(lambda: "desktop/away" in texts(widget.card))
    click(widget, "away work")
    assert spin(lambda: widget.opened == [("desktop", "%away")])
    click(widget, "Hide sessions on desktop")
    assert "desktop/away" not in texts(widget.card)


def test_the_top_left_corner_stays_when_the_window_folds(widget):
    """macOS measures from the bottom, so a shorter window would drop down the screen."""
    corner, height = widget._corner(), widget.panel.frame().size.height
    widget._fold()
    assert widget.panel.frame().size.height < height
    assert widget._corner() == corner
    widget.save()
    assert mac.Widget(widget.board.path)._corner() == corner
