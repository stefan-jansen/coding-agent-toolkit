#!/usr/bin/env bash
# Start the widget at login; --uninstall reverses that.
#
#   ./install.sh               Linux: app-grid entry + autostart. macOS: login item, started now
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

LABEL=io.github.stefanjansen.agent-widget
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

plist() {
    python3 - "$@" <<'PYTHON'
import os, plistlib, sys
label, uv, widget = sys.argv[1:]
log = os.path.expanduser("~/Library/Logs/agent-widget.log")
run = [uv, "run", "--quiet", "--no-project", "--python", ">=3.10"]
run += ["--with", "pyobjc-framework-Quartz>=11", "python", widget]
sys.stdout.buffer.write(plistlib.dumps({
    "Label": label, "ProgramArguments": run, "RunAtLoad": True,
    "EnvironmentVariables": {"PATH": os.environ["PATH"]},  # finds tmux and the terminal
    "StandardOutPath": log, "StandardErrorPath": log,
}))
PYTHON
}

mac() {
    local domain; domain="gui/$(id -u)"
    case "${1:-}" in
        "")
            local uv; uv=$(command -v uv) || { echo "needs uv: brew install uv" >&2; exit 1; }
            command -v tmux >/dev/null || { echo "tmux is not on PATH" >&2; exit 1; }
            mkdir -p "$(dirname "$PLIST")"
            plist "$LABEL" "$uv" "$HERE" > "$PLIST"
            launchctl bootout "$domain/$LABEL" 2>/dev/null || true
            for _ in 1 2 3 4 5; do  # bootout returns before the old one is gone
                launchctl bootstrap "$domain" "$PLIST" 2>/dev/null && break
                sleep 1
            done
            launchctl print "$domain/$LABEL" >/dev/null
            echo "installed and started: $PLIST"
            echo "after you quit it: launchctl kickstart $domain/$LABEL"
            ;;
        --uninstall)
            launchctl bootout "$domain/$LABEL" 2>/dev/null || true
            if [ -e "$PLIST" ]; then
                mv "$PLIST" "$HOME/.Trash/"
                echo "trashed: $PLIST"
            fi
            ;;
        *) echo "usage: $0 [--uninstall]" >&2; exit 2 ;;
    esac
}

if [ "$(uname)" = Darwin ]; then
    mac "$@"
    exit
fi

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
