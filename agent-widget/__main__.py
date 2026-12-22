"""Start the widget: python3 path/to/agent-widget"""

import os
import sys


def linux() -> int:
    # Keep-above and positioning need an X11 window; see agent_widget/window.py.
    os.environ.setdefault("GDK_BACKEND", "x11")
    try:
        from gi.repository import GLib
    except ImportError:
        sys.exit("agent-widget needs PyGObject and GTK 3: apt install python3-gi gir1.2-gtk-3.0")
    GLib.set_prgname("agent-widget")
    GLib.set_application_name("Agent Widget")
    from agent_widget.ui import AgentApp

    return AgentApp().run(sys.argv[:1])


def mac() -> int:
    try:
        from agent_widget.mac import run
    except ImportError as error:
        sys.exit(f"agent-widget needs pyobjc-framework-Quartz; install.sh provides it ({error})")
    return run()


if __name__ == "__main__":
    raise SystemExit(mac() if sys.platform == "darwin" else linux())
