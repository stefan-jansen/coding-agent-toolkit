"""Driving a GTK window from a test."""

import time

from gi.repository import Gdk, GLib, Gtk


def spin(seconds=0.0, until=None):
    ctx = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while True:
        while ctx.pending():
            ctx.iteration(False)
        if until is not None and until():
            return True
        if time.monotonic() >= end:
            return until() if until else True
        time.sleep(0.01)


def click(win, widget):
    """A real press/release pair at the centre of `widget`, through the window's handlers."""
    alloc = widget.get_allocation()
    gdk_window = widget.get_window()
    ox, oy = gdk_window.get_origin()[1:]
    x, y = alloc.x + alloc.width / 2, alloc.y + alloc.height / 2
    for kind in (Gdk.EventType.BUTTON_PRESS, Gdk.EventType.BUTTON_RELEASE):
        event = Gdk.Event.new(kind)
        event.button.window = gdk_window
        event.button.button = 1
        event.button.x, event.button.y = x, y
        event.button.x_root, event.button.y_root = ox + x, oy + y
        event.button.time = Gtk.get_current_event_time()
        event.button.device = Gdk.Display.get_default().get_default_seat().get_pointer()
        handler = win._on_press if kind == Gdk.EventType.BUTTON_PRESS else win._on_release
        handler(win, event.button)
