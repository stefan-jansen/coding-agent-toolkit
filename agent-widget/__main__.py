"""Start the widget: python3 path/to/agent-widget"""

import os
import sys

# Keep-above and positioning need an X11 window; see agent_widget/window.py.
os.environ.setdefault("GDK_BACKEND", "x11")

try:
    from gi.repository import GLib
except ImportError:
    sys.exit("agent-widget needs PyGObject and GTK 3: apt install python3-gi gir1.2-gtk-3.0")

GLib.set_prgname("agent-widget")
GLib.set_application_name("Agent Widget")

from agent_widget.ui import AgentApp  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(AgentApp().run(sys.argv[:1]))
