import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Mtk from 'gi://Mtk';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {SelectArea} from 'resource:///org/gnome/shell/ui/screenshot.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const XML = `<node><interface name="org.tinyshot.Selection">
<method name="Select"><arg type="s" direction="out" name="result"/></method>
<method name="Layout"><arg type="s" direction="out" name="result"/></method>
</interface></node>`;

// The portal's full-screen capture uses this same stage rectangle and scale.
function layout() {
    const width = global.stage.width;
    const height = global.stage.height;
    const [ok, pw, ph, scale] = global.stage.get_capture_final_size(
        new Mtk.Rectangle({x: 0, y: 0, width, height}));
    if (!ok)
        throw new Error('Cannot determine screenshot coordinate mapping');
    return {stage_size: [width, height], image_size: [pw, ph], scale,
        monitors: Main.layoutManager.monitors.map(m =>
            [m.x, m.y, m.width, m.height,
                global.display.get_monitor_scale(m.index)])};
}

export default class TinyshotExtension extends Extension {
    enable() {
        this._selector = null;
        this._cancelSelection = null;
        this._dbus = Gio.DBusExportedObject.wrapJSObject(XML, this);
        this._dbus.export(Gio.DBus.session, '/org/tinyshot/Selection');
    }

    Layout() {
        return JSON.stringify(layout());
    }

    async SelectAsync(_params, invocation) {
        if (this._selector || Main.sessionMode.isLocked ||
            Main.sessionMode.isGreeter || Main.screenshotUI.visible ||
            new Gio.Settings({schema_id: 'org.gnome.desktop.lockdown'}).get_boolean('disable-save-to-disk')) {
            invocation.return_dbus_error('org.tinyshot.Selection.Busy',
                'Selection unavailable in the current Shell state');
            return;
        }
        let before;
        try {
            before = JSON.stringify(layout());
        } catch (e) {
            invocation.return_dbus_error('org.tinyshot.Selection.Failed', e.message);
            return;
        }
        const selector = new SelectArea();
        this._selector = selector;
        // Ungrabbing alone need not settle SelectArea's promise (for example
        // if a Shell lifecycle change interrupts it). Settle our request too.
        let cancel;
        const cancelled = new Promise((_resolve, reject) => {
            cancel = message => {
                reject(new Error(message));
                selector.hide();
                selector._grabHelper.ungrab();
            };
        });
        this._cancelSelection = cancel;
        let watch = null;
        let timer = null;
        try {
            const selection = selector.selectAsync();
            watch = Gio.bus_watch_name_on_connection(Gio.DBus.session,
                invocation.get_sender(), Gio.BusNameWatcherFlags.NONE, null,
                () => cancel('Selection client disconnected'));
            timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 300, () => {
                timer = null; // The one-shot source removes itself.
                cancel('Selection timed out');
                return GLib.SOURCE_REMOVE;
            });
            const rect = await Promise.race([selection, cancelled]);
            // selectAsync schedules destruction at idle. Hide synchronously before
            // replying so no overlay can be painted by the later portal capture.
            selector.hide();
            if (!rect)
                throw new Error('Selection cancelled');
            const current = layout();
            if (JSON.stringify(current) !== before)
                throw new Error('Display layout changed during selection');
            invocation.return_value(new GLib.Variant('(s)', [JSON.stringify({
                layout: current,
                rectangle: [rect.x, rect.y, rect.width, rect.height],
            })]));
        } catch (e) {
            selector.hide();
            invocation.return_dbus_error('org.tinyshot.Selection.Cancelled', e.message);
        } finally {
            if (watch !== null)
                Gio.bus_unwatch_name(watch);
            if (timer !== null)
                GLib.source_remove(timer);
            if (this._selector === selector) {
                this._selector = null;
                this._cancelSelection = null;
            }
        }
    }

    disable() {
        this._cancelSelection?.('Extension disabled during selection');
        this._dbus?.unexport();
        this._dbus = null;
    }
}
