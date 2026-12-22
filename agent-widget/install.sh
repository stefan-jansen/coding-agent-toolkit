#!/usr/bin/env bash
# Add the widget to the app grid and start it at login; --uninstall reverses that.
#
#   ./install.sh               app-grid entry + autostart
#   ./install.sh --extension   also install the GNOME extension that raises the terminal
#   ./install.sh --uninstall   move everything installed here to the trash
#
# No root, and a second run changes nothing. The widget runs from this checkout, so keep it.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
APP="$DATA/applications/agent-widget.desktop"
AUTOSTART="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/agent-widget.desktop"
UUID=agent-widget-focus@stefan-jansen.github.io
EXTENSION="$DATA/gnome-shell/extensions/$UUID"
PYTHON=/usr/bin/python3  # PyGObject comes with the system Python

entry() {
    cat <<DESKTOP
[Desktop Entry]
Type=Application
Name=Agent Widget
Comment=Coding agent sessions that wait for you
Exec=$PYTHON "$HERE"
Icon=utilities-terminal
Terminal=false
Categories=Development;
StartupWMClass=agent-widget
StartupNotify=false
DESKTOP
}

case "${1:-}" in
    ""|--extension)
        "$PYTHON" -c 'import gi; gi.require_version("Gtk", "3.0")' 2>/dev/null || {
            echo "needs PyGObject and GTK 3: sudo apt install python3-gi gir1.2-gtk-3.0" >&2
            exit 1
        }
        mkdir -p "$(dirname "$APP")" "$(dirname "$AUTOSTART")"
        entry > "$APP"
        entry > "$AUTOSTART"
        echo "installed: $APP, $AUTOSTART"
        echo "start it from the app grid, or: python3 $HERE"
        if [ "${1:-}" = --extension ]; then
            mkdir -p "$EXTENSION"
            cp "$HERE/gnome-extension/metadata.json" "$HERE/gnome-extension/extension.js" "$EXTENSION/"
            echo "installed: $EXTENSION"
            echo "log out and in, then: gnome-extensions enable $UUID"
        fi
        ;;
    --uninstall)
        for path in "$APP" "$AUTOSTART" "$EXTENSION"; do
            if [ -e "$path" ]; then
                gio trash "$path"
                echo "trashed: $path"
            fi
        done
        ;;
    *) echo "usage: $0 [--extension|--uninstall]" >&2; exit 2 ;;
esac
