// On Wayland only the shell may raise another program's window, so the shell answers
//   gdbus call --session --dest org.gnome.Shell \
//     --object-path /io/github/stefanjansen/AgentWidgetFocus \
//     --method io.github.stefanjansen.AgentWidgetFocus.Focus org.wezfurlong.wezterm
// It activates that app's last used window and returns whether the app has one.
import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const PATH = '/io/github/stefanjansen/AgentWidgetFocus';
const INTERFACE = `<node><interface name="io.github.stefanjansen.AgentWidgetFocus">
  <method name="Focus">
    <arg type="s" direction="in" name="app"/><arg type="b" direction="out" name="found"/>
  </method>
</interface></node>`;

export default class AgentWidgetFocus extends Extension {
    enable() {
        this._dbus = Gio.DBusExportedObject.wrapJSObject(INTERFACE, this);
        this._dbus.export(Gio.DBus.session, PATH);
    }

    disable() {
        this._dbus.unexport();
        this._dbus = null;
    }

    Focus(app) {
        const tracker = Shell.WindowTracker.get_default();
        const win = global.display.get_tab_list(Meta.TabList.NORMAL_ALL, null).find(w =>
            tracker.get_window_app(w)?.get_id()?.toLowerCase().startsWith(app.toLowerCase()));
        if (!win)
            return false;
        win.activate(global.get_current_time());
        return true;
    }
}
