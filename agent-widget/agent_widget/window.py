"""A small undecorated always-on-top window.

The whole window is a drag handle: a press that moves more than a few pixels starts a window
move, and a press that does not is a click, which goes to `clicked`. Position, size and the
collapsed flag are saved a moment after they change.

Keep-above, move() and get_position() work only for X11 windows in GTK 3, so
__main__ sets GDK_BACKEND=x11 and runs on XWayland in a Wayland session.
"""

from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from agent_widget.state import WindowState, save  # noqa: E402

DRAG_THRESHOLD = 4
SAVE_DEBOUNCE_MS = 1000

BASE_CSS = b"""
.card {
  background-color: rgba(22, 22, 26, 0.94);
  border-radius: 10px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  color: #ececf1;
}
.dim { color: #9a9aa5; }
.small { font-size: 0.85em; }
.status { color: #f5a524; font-size: 0.85em; }
.row { padding: 3px 6px; border-radius: 6px; }
.row:hover { background-color: rgba(255, 255, 255, 0.07); }
button.flat { padding: 2px; min-height: 0; min-width: 0; }
separator { background-color: rgba(255, 255, 255, 0.08); }
"""


def make_label(css: tuple[str, ...] = (), ellipsize: bool = True, xalign: float = 0.0) -> Gtk.Label:
    widget = Gtk.Label(xalign=xalign)
    if ellipsize:
        widget.set_ellipsize(Pango.EllipsizeMode.END)
        # Without this, GTK 3 asks for the full text width and the window grows
        # to fit the longest row instead of truncating it.
        widget.set_max_width_chars(1)
        widget.set_hexpand(True)
    for cls in css:
        widget.get_style_context().add_class(cls)
    return widget


def icon_button(icon: str, tooltip: str, on_click) -> Gtk.Button:
    button = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
    button.set_relief(Gtk.ReliefStyle.NONE)
    button.get_style_context().add_class("flat")
    button.set_tooltip_text(tooltip)
    button.set_can_focus(False)
    button.connect("clicked", lambda _b: on_click())
    return button


class FloatingWindow(Gtk.ApplicationWindow):
    def __init__(
        self,
        app: Gtk.Application,
        title: str,
        icon: str,
        css: bytes,
        width: int,
        state: WindowState,
        state_path: Path,
    ) -> None:
        super().__init__(application=app, title=title)
        self.state = state
        self._state_path = state_path
        self._width = width
        self._save_id = 0
        self._press: tuple[float, float, int] | None = None
        self._setup_window(icon, css)

    def clicked(self, event) -> bool:
        """A press and release without a drag; return whether something was there to click."""
        return False

    def _setup_window(self, icon: str, css: bytes) -> None:
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_resizable(False)
        self.set_default_size(self._width, -1)
        self.set_icon_name(icon)
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)
        self.set_app_paintable(True)
        self.connect("draw", self._draw_transparent)
        provider = Gtk.CssProvider()
        provider.load_from_data(BASE_CSS + css)
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
        )
        self.connect("button-press-event", self._on_press)
        self.connect("motion-notify-event", self._on_motion)
        self.connect("button-release-event", self._on_release)
        self.connect("configure-event", self._on_configure)
        self.connect("destroy", self._on_destroy)

    @staticmethod
    def _draw_transparent(_widget, cr) -> bool:
        cr.set_source_rgba(0, 0, 0, 0)
        cr.set_operator(1)  # cairo.OPERATOR_SOURCE
        cr.paint()
        cr.set_operator(2)  # cairo.OPERATOR_OVER
        return False

    def _on_press(self, _widget, event) -> bool:
        if event.type != Gdk.EventType.BUTTON_PRESS or event.button != 1:
            return False
        self._press = (event.x_root, event.y_root, event.time)
        return False

    def _on_motion(self, _widget, event) -> bool:
        if self._press is None:
            return False
        x, y, _ = self._press
        if abs(event.x_root - x) > DRAG_THRESHOLD or abs(event.y_root - y) > DRAG_THRESHOLD:
            self._press = None
            self.begin_move_drag(1, int(x), int(y), event.time)
            return True
        return False

    def _on_release(self, _widget, event) -> bool:
        if self._press is None or event.button != 1:
            return False
        self._press = None
        return self.clicked(event)

    def _restore_position(self) -> None:
        x, y = self.state.x, self.state.y
        display = Gdk.Display.get_default()
        on_screen = False
        if x is not None and y is not None:
            for i in range(display.get_n_monitors()):
                geo = display.get_monitor(i).get_geometry()
                if geo.x <= x < geo.x + geo.width and geo.y <= y < geo.y + geo.height:
                    on_screen = True
        if on_screen:
            self.move(x, y)
        else:
            # Wayland and some X servers mark no monitor primary.
            monitor = display.get_primary_monitor() or display.get_monitor(0)
            geo = monitor.get_workarea()
            self.move(geo.x + geo.width - self._width - 24, geo.y + 24)

    def _on_configure(self, _widget, _event) -> bool:
        self._schedule_save()
        return False

    def _schedule_save(self) -> None:
        if self._save_id:
            GLib.source_remove(self._save_id)
        self._save_id = GLib.timeout_add(SAVE_DEBOUNCE_MS, self._save)

    def _save(self) -> bool:
        self._save_id = 0
        x, y = self.get_position()
        w, h = self.get_size()
        self.state.x, self.state.y = int(x), int(y)
        self.state.width, self.state.height = int(w), int(h)
        save(self.state, self._state_path)
        return False

    def _on_destroy(self, _widget) -> None:
        if self._save_id:
            GLib.source_remove(self._save_id)
            self._save()
