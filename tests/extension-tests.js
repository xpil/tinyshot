// Run with gjs. Mocked Shell lifecycle tests, not desktop integration.
const {GLib: RealGLib} = imports.gi;
let timeoutCallback, vanishedCallback;
let removed = 0, unwatched = 0;
const GLib = {
    Variant: RealGLib.Variant, MainLoop: RealGLib.MainLoop,
    file_get_contents: RealGLib.file_get_contents,
    PRIORITY_DEFAULT: 0, SOURCE_REMOVE: false,
    timeout_add_seconds(_priority, seconds, callback) {
        if (seconds !== 300) throw new Error('Timeout changed');
        timeoutCallback = callback;
        return 1;
    },
    source_remove() { removed++; },
};
const [ok, bytes] = GLib.file_get_contents('gnome-extension/tinyshot@tinyshot.local/extension.js');
if (!ok) throw new Error('Missing extension');
let source = new TextDecoder().decode(bytes).replace(/^import .*;\n/gm, '')
    .replace('export default class TinyshotExtension', 'class TinyshotExtension');
const Gio = {
    Settings: class { get_boolean() { return false; } },
    DBus: {session: {}}, BusNameWatcherFlags: {NONE: 0},
    bus_watch_name_on_connection(_bus, _name, _flags, _appeared, vanished) {
        vanishedCallback = vanished; return 1;
    }, bus_unwatch_name() { unwatched++; },
    DBusExportedObject: {wrapJSObject() { return {export() {}, unexport() {}}; }},
};
const Mtk = {Rectangle: class { constructor(data) { Object.assign(this, data); } }};
const Main = {layoutManager: {monitors: [{index: 0, x: 0, y: 0, width: 200, height: 100}]},
    sessionMode: {}, screenshotUI: {visible: false}};
const global = {stage: {width: 200, height: 100,
    get_capture_final_size() { return [true, 300, 150, 1.5]; }},
    display: {get_monitor_scale() { return 1.5; }}};
class Extension {}
let cancelled = false;
let hidden = false;
let pending = false, resolveSelection, ungrabs = 0;
class SelectArea {
    constructor() { this._grabHelper = {ungrab() { ungrabs++; }}; }
    async selectAsync() {
        if (pending) return new Promise(resolve => { resolveSelection = resolve; });
        return cancelled ? null : {x: 10, y: 20, width: 30, height: 40};
    }
    hide() { hidden = true; }
}
const Tinyshot = new Function('Gio', 'GLib', 'Mtk', 'Main', 'global', 'Extension', 'SelectArea',
    source + '\nreturn TinyshotExtension;')(Gio, GLib, Mtk, Main, global, Extension, SelectArea);
const loop = new GLib.MainLoop(null, false);
(async () => {
    const extension = new Tinyshot();
    extension.enable();
    let result;
    const invocation = {get_sender() { return ':1.2'; },
        return_value(value) {
            if (!hidden) throw new Error('Reply before hiding overlay');
            result = JSON.parse(value.deep_unpack()[0]);
        },
        return_dbus_error(name) { result = name; },
    };
    await extension.SelectAsync([], invocation);
    if (result.layout.scale !== 1.5 || result.rectangle[2] !== 30)
        throw new Error('Incorrect selection');
    cancelled = true;
    await extension.SelectAsync([], invocation);
    if (result !== 'org.tinyshot.Selection.Cancelled') throw new Error('Cancellation lost');
    Main.sessionMode.isLocked = true;
    await extension.SelectAsync([], invocation);
    if (result !== 'org.tinyshot.Selection.Busy') throw new Error('Lock check lost');
    Main.sessionMode.isLocked = false;
    pending = true;
    for (const action of ['timeout', 'disable', 'disconnect']) {
        hidden = false;
        let replies = 0, message;
        const request = {...invocation,
            return_value() { replies++; },
            return_dbus_error(name, text) { replies++; result = name; message = text; },
        };
        const oldRemoved = removed, oldUnwatched = unwatched, oldUngrabs = ungrabs;
        const selection = extension.SelectAsync([], request);
        // A simultaneous request must leave the original request intact.
        await extension.SelectAsync([], invocation);
        if (result !== 'org.tinyshot.Selection.Busy') throw new Error('Concurrent request allowed');
        if (action === 'timeout') {
            if (timeoutCallback() !== GLib.SOURCE_REMOVE) throw new Error('Repeating timeout');
        } else if (action === 'disable') {
            extension.disable();
        } else {
            vanishedCallback();
        }
        await selection;
        if (!hidden || ungrabs !== oldUngrabs + 1 || replies !== 1 ||
            result !== 'org.tinyshot.Selection.Cancelled' || !message ||
            extension._selector !== null || unwatched !== oldUnwatched + 1 ||
            removed !== oldRemoved + (action === 'timeout' ? 0 : 1))
            throw new Error(`Incomplete cleanup: ${action}`);
        // A late Shell completion must not reply to D-Bus a second time.
        resolveSelection({x: 1, y: 2, width: 3, height: 4});
        await Promise.resolve();
        if (replies !== 1) throw new Error('Duplicate reply');
        if (action === 'disable') extension.enable();
    }
    pending = false;
    cancelled = false;
    Main.layoutManager.monitors = [
        {index: 0, x: -100, y: -50, width: 100, height: 100},
        {index: 1, x: 0, y: 0, width: 100, height: 100},
    ];
    global.display.get_monitor_scale = index => index === 0 ? 1.25 : 1.5;
    await extension.SelectAsync([], invocation);
    if (JSON.stringify(result.layout.monitors) !==
        JSON.stringify([[-100, -50, 100, 100, 1.25], [0, 0, 100, 100, 1.5]]))
        throw new Error('Monitor metadata lost');
    extension.disable();
    print('ok - mocked Shell extension lifecycle');
})().catch(e => { printerr(e.stack); imports.system.exit(1); }).finally(() => loop.quit());
loop.run();
