"""Portal tests use synthetic images and a fake bus, never the desktop portal."""
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True

spec = importlib.util.spec_from_file_location("portal", Path(__file__).resolve().parents[1] / "tinyshot-portal.py")
portal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(portal)
Gio, GLib, Gtk, Gdk, GdkPixbuf = portal.bindings()


class FakeBus:
    def __init__(self, code=0, values=None, delayed=False, changed_handle=False, never_response=False):
        self.code = code
        self.values = {"uri": GLib.Variant("s", "file:///tmp/screen.png")} if values is None else values
        self.delayed = delayed
        self.changed_handle = changed_handle
        self.never_response = never_response
        self.subscriptions = {}
        self.closed = False
        self.next_id = 0

    def get_unique_name(self):
        return ":1.123"

    def signal_subscribe(self, sender, interface, signal, path, arg, flags, callback):
        self.next_id += 1
        self.subscriptions[self.next_id] = (path, callback)
        return self.next_id

    def signal_unsubscribe(self, subscription):
        del self.subscriptions[subscription]

    def call_sync(self, *args):
        options = args[4].unpack()[1]
        self.options = options
        path = "/org/freedesktop/portal/desktop/request/1_123/" + options["handle_token"]
        if self.changed_handle:
            path += "_different"

        def deliver():
            for expected, callback in list(self.subscriptions.values()):
                if expected == path:
                    callback(self, None, path, None, None, GLib.Variant("(ua{sv})", (self.code, self.values)))
            return False

        if self.never_response:
            pass
        elif self.delayed or self.changed_handle:
            GLib.idle_add(deliver)
        else:
            deliver()
        return GLib.Variant("(o)", (path,))

    def call(self, *args):
        self.closed = True


class PortalTests(unittest.TestCase):
    def test_immediate_and_delayed_portal_responses(self):
        for delayed, changed in ((False, False), (True, False), (True, True)):
            bus = FakeBus(delayed=delayed, changed_handle=changed)
            self.assertEqual(portal.screenshot_uri(bus, Gio, GLib), "file:///tmp/screen.png")
            self.assertFalse(bus.options["interactive"])
            self.assertEqual(bus.subscriptions, {})

    def test_denial_and_failure(self):
        for code, text in ((1, "denied"), (2, "failed")):
            bus = FakeBus(code=code)
            with self.assertRaisesRegex(RuntimeError, text):
                portal.screenshot_uri(bus, Gio, GLib)
            self.assertEqual(bus.subscriptions, {})

    def test_timeout_closes_request(self):
        bus = FakeBus(never_response=True)
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            portal.screenshot_uri(bus, Gio, GLib, timeout_seconds=1)
        self.assertTrue(bus.closed)
        self.assertEqual(bus.subscriptions, {})

    def test_missing_image(self):
        with self.assertRaisesRegex(RuntimeError, "no image"):
            portal.screenshot_uri(FakeBus(values={}), Gio, GLib)

    def test_drag_scaling_and_direction(self):
        self.assertEqual(portal.pixel_rectangle((40, 30), (10, 5), (100, 50), (200, 100)), (20, 10, 60, 50))
        self.assertEqual(portal.pixel_rectangle((-10, -5), (120, 60), (100, 50), (200, 100)), (0, 0, 200, 100))
        self.assertEqual(portal.pixel_rectangle((1.5, 1.5), (1.5, 1.5), (100, 50), (200, 100)), (3, 3, 0, 0))

    def test_invalid_or_changed_geometry(self):
        for data in ({}, {"image_size": [100, 50], "rectangle": [0, 0, 1, 1]},
                     {"image_size": [200, 100], "rectangle": [-1, 0, 20, 20]},
                     {"image_size": [200, 100], "rectangle": [0, 0, 201, 1]},
                     {"image_size": [200, 100], "rectangle": [True, 0, 1, 1]}):
            with self.assertRaises(RuntimeError):
                portal.validate_geometry(data, (200, 100))

    def test_kde_layout_and_fractional_coordinate_mapping(self):
        # A 200% output has half-resolution logical geometry in KScreen while
        # slurp reports logical dimensions and the portal PNG is physical.
        single = [{"name": "DP-1", "x": 0, "y": 0, "width": 1920,
                   "height": 1080, "scale": 2}]
        self.assertEqual(portal.kde_rectangle((100, 100, 500, 800), single,
                                              (3840, 2160)),
                         [200, 200, 1000, 1600])

        monitors = [
            {"name": "left", "x": -1280, "y": 0, "width": 1280, "height": 1024, "scale": 1.25},
            {"name": "main", "x": 0, "y": -120, "width": 1920, "height": 1080, "scale": 1.5},
        ]
        # Negative offsets and mixed fractional scales use each monitor's own
        # local mapping into the physical desktop image.
        self.assertEqual(portal.kde_rectangle((-100, 100, 200, 200), monitors,
                                              (4480, 1620)),
                         [1475, 305, 275, 325])
        self.assertEqual(portal.parse_slurp_geometry("-1280,0 1280x1024"),
                         (-1280.0, 0.0, 1280.0, 1024.0))
        with self.assertRaisesRegex(RuntimeError, "invalid rectangle"):
            portal.parse_slurp_geometry("garbage")

    def test_kscreen_mode_size_is_converted_to_logical_geometry(self):
        config = {"outputs": [{"enabled": True, "connected": True,
                   "name": "DP-1", "pos": {"x": 0, "y": 0},
                   "size": {"width": 3840, "height": 2160}, "scale": 2}]}
        with patch.object(portal.subprocess, "check_output",
                          return_value=json.dumps(config)):
            layout = portal.kde_layout()
        self.assertEqual(layout, [{"name": "DP-1", "x": 0, "y": 0,
                                   "width": 1920, "height": 1080, "scale": 2}])
        self.assertEqual(portal.kde_rectangle((50, 50, 500, 800), layout,
                                              (3840, 2160)),
                         [100, 100, 1000, 1600])

    def test_native_mapping(self):
        for scale in (1, 1.25, 1.5, 2):
            size = (int(200 * scale), int(100 * scale))
            selection = {"layout": {"stage_size": [200, 100],
                         "image_size": list(size), "scale": scale},
                         "rectangle": [10, 20, 30, 40]}
            self.assertEqual(portal.native_rectangle(selection, size),
                             [math.floor(10*scale), math.floor(20*scale),
                              math.ceil(40*scale)-math.floor(10*scale),
                              math.ceil(60*scale)-math.floor(20*scale)])
            for rect in ([0, 0, 0, 10], [-1, 0, 1, 1], [190, 0, 20, 1]):
                selection["rectangle"] = rect
                with self.assertRaises(RuntimeError):
                    portal.native_rectangle(selection, size)
            selection["rectangle"] = [10, 20, 30, 40]
            with self.assertRaisesRegex(RuntimeError, "does not match"):
                portal.native_rectangle(selection, (size[0]+1, size[1]))

    def test_native_fallback_and_errors(self):
        with patch.dict(os.environ, {"TINYSHOT_SELECTOR": "auto"}):
            with patch.object(portal, "native_call", side_effect=portal.NativeUnavailable):
                self.assertIsNone(portal.native_selection(None, Gio, GLib))
            for message in ("cancelled", "busy", "failed", "invalid"):
                with patch.object(portal, "native_call", side_effect=RuntimeError(message)):
                    with self.assertRaisesRegex(RuntimeError, message):
                        portal.native_selection(None, Gio, GLib)
        with patch.dict(os.environ, {"TINYSHOT_SELECTOR": "native"}), \
             patch.object(portal, "native_call", side_effect=portal.NativeUnavailable):
            with self.assertRaises(portal.NativeUnavailable):
                portal.native_selection(None, Gio, GLib)

    def test_native_capture_order_repeat_and_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "screen.png"
            output = Path(directory) / "result.png"
            image = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 200, 100)
            image.fill(0x336699ff)
            image.savev(str(source), "png", [], [])
            layout = {"stage_size": [200, 100], "image_size": [200, 100],
                      "scale": 1, "monitors": [[0, 0, 200, 100, 1]]}
            selection = {"layout": layout, "rectangle": [10, 20, 30, 40]}
            events = []
            def select(*args):
                events.append("select")
                return selection
            def capture(*args):
                events.append("capture")
                return source.as_uri()
            from io import StringIO
            geometry = StringIO()
            with patch.object(Gio, "bus_get_sync", return_value=object()), \
                 patch.object(portal, "native_selection", side_effect=select) as native, \
                 patch.object(portal, "native_call", return_value=layout), \
                 patch.object(portal, "screenshot_uri", side_effect=capture) as screenshot, \
                 patch.object(portal, "select_rectangle", side_effect=AssertionError("GTK opened")):
                argv = ["portal", "select", "--geometry", "unused", "--output", str(output)]
                with patch.object(sys, "argv", argv), patch.object(sys, "stdout", geometry):
                    portal.main()
                self.assertEqual(events, ["select", "capture"])
                state = geometry.getvalue().strip()
                self.assertEqual(json.loads(state)["native_layout"], layout)
                with patch.object(sys, "argv", ["portal", "repeat", "--geometry", state,
                                               "--output", str(output)]):
                    portal.main()
                self.assertEqual(native.call_count, 1)
                for failure in ("cancelled", "selection failed"):
                    native.side_effect = RuntimeError(failure)
                    screenshot.reset_mock()
                    with patch.object(sys, "argv", argv), self.assertRaises(RuntimeError):
                        portal.main()
                    screenshot.assert_not_called()
                native.side_effect = select
                screenshot.side_effect = RuntimeError("capture failed")
                output.unlink()
                with patch.object(sys, "argv", argv), self.assertRaisesRegex(RuntimeError, "capture failed"):
                    portal.main()
                self.assertFalse(output.exists())

    def test_remote_unavailable_errors(self):
        class MissingBus:
            def call_sync(self, *args):
                raise GLib.Error("extension removed")

        for name in ("UnknownMethod", "UnknownObject", "UnknownInterface",
                     "ServiceUnknown", "NameHasNoOwner"):
            with self.subTest(name=name), \
                 patch.object(Gio.DBusError, "get_remote_error",
                              return_value="org.freedesktop.DBus.Error." + name):
                with patch.dict(os.environ, {"TINYSHOT_SELECTOR": "auto"}):
                    self.assertIsNone(portal.native_selection(MissingBus(), Gio, GLib))
                with patch.dict(os.environ, {"TINYSHOT_SELECTOR": "native"}):
                    with self.assertRaises(portal.NativeUnavailable):
                        portal.native_selection(MissingBus(), Gio, GLib)
        for name in ("Cancelled", "Busy", "Failed"):
            with patch.object(Gio.DBusError, "get_remote_error",
                              return_value="org.tinyshot.Selection." + name):
                with self.assertRaisesRegex(RuntimeError, "native selection failed"):
                    portal.native_selection(MissingBus(), Gio, GLib)

    def test_multimonitor_native_selection_and_repeat(self):
        from io import StringIO
        import copy
        # Monitor coordinates are layout metadata; crop coordinates are stage
        # units, and use the composite capture scale rather than monitor scales.
        layouts = [
            {"stage_size": [200, 120], "image_size": [300, 180], "scale": 1.5,
             "monitors": [[-100, 0, 100, 120, 1.25], [0, 0, 100, 120, 1.5]]},
            {"stage_size": [200, 160], "image_size": [350, 280], "scale": 1.75,
             "monitors": [[0, -80, 100, 80, 1.25], [-100, 0, 200, 80, 1.75]]},
        ]
        for layout in layouts:
            for rectangle in ([1, 1, 33, 27], [90, 70, 25, 30],
                              [190, layout["stage_size"][1] - 10, 10, 10]):
                with self.subTest(layout=layout, rectangle=rectangle), \
                     tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    source, selected, repeated = (root / name for name in
                                                   ("screen.png", "select.png", "repeat.png"))
                    width, height = layout["image_size"]
                    # A spatial pattern makes wrong crop offsets observable.
                    pixels = bytes(component for y in range(height) for x in range(width)
                                   for component in (x % 256, y % 256, (x + y) % 256))
                    image = GdkPixbuf.Pixbuf.new_from_bytes(
                        GLib.Bytes.new(pixels), GdkPixbuf.Colorspace.RGB,
                        False, 8, width, height, width * 3)
                    image.savev(str(source), "png", [], [])
                    scale = layout["scale"]
                    x, y, w, h = rectangle
                    left, top = math.floor(x * scale), math.floor(y * scale)
                    right, bottom = math.ceil((x+w) * scale), math.ceil((y+h) * scale)
                    expected = [left, top, right-left, bottom-top]
                    geometry = StringIO()
                    with patch.object(Gio, "bus_get_sync", return_value=object()), \
                         patch.object(portal, "native_selection", return_value={
                             "layout": layout, "rectangle": rectangle}) as native, \
                         patch.object(portal, "native_call", return_value=layout) as call, \
                         patch.object(portal, "screenshot_uri", return_value=source.as_uri()) as capture, \
                         patch.object(portal, "select_rectangle", side_effect=AssertionError("GTK opened")):
                        with patch.object(sys, "argv", ["portal", "select", "--geometry", "unused",
                                                       "--output", str(selected)]), \
                             patch.object(sys, "stdout", geometry):
                            portal.main()
                        state = geometry.getvalue().strip()
                        self.assertEqual(json.loads(state), {"image_size": [width, height],
                                         "rectangle": expected, "native_layout": layout})
                        argv = ["portal", "repeat", "--geometry", state, "--output", str(repeated)]
                        with patch.object(sys, "argv", argv):
                            portal.main()
                        self.assertEqual(native.call_count, 1)
                        self.assertEqual(selected.read_bytes(), repeated.read_bytes())
                        crop = GdkPixbuf.Pixbuf.new_from_file(str(repeated))
                        self.assertEqual([crop.get_width(), crop.get_height()], expected[2:])
                        self.assertEqual(bytes(crop.get_pixels())[:3],
                                         bytes((left % 256, top % 256, (left+top) % 256)))
                        for index, value in ((0, -99), (1, -79), (4, 1.5)):
                            changed = copy.deepcopy(layout)
                            changed["monitors"][0][index] = value
                            call.return_value = changed
                            capture.reset_mock()
                            with patch.object(sys, "argv", argv), \
                                 self.assertRaisesRegex(RuntimeError, "layout changed"):
                                portal.main()
                            capture.assert_not_called()
                        call.return_value = layout
                        # Removal fails before capture: saved native geometry cannot
                        # safely be validated using only the PNG dimensions.
                        call.side_effect = portal.NativeUnavailable("extension removed")
                        capture.reset_mock()
                        before = repeated.read_bytes()
                        with patch.object(sys, "argv", argv), \
                             self.assertRaisesRegex(portal.NativeUnavailable, "removed"):
                            portal.main()
                        capture.assert_not_called()
                        self.assertEqual(repeated.read_bytes(), before)
                        # Removal between the initial validation and capture also
                        # preserves the previous output.
                        call.side_effect = [layout, portal.NativeUnavailable("extension removed")]
                        with patch.object(sys, "argv", argv), \
                             self.assertRaises(portal.NativeUnavailable):
                            portal.main()
                        self.assertEqual(repeated.read_bytes(), before)

    @unittest.skipUnless(os.environ.get("TINYSHOT_TEST_GUI") == "1", "requires a test display")
    def test_selector_drag_and_escape(self):
        pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 200, 100)
        pixbuf.fill(0x336699ff)

        def drag():
            window = next(w for w in Gtk.Window.list_toplevels() if w.get_visible())
            canvas = window.get_child().get_children()[1]
            for signal, event_type, x, y in (
                    ("button-press-event", Gdk.EventType.BUTTON_PRESS, 40, 60),
                    ("motion-notify-event", Gdk.EventType.MOTION_NOTIFY, 10, 20),
                    ("button-release-event", Gdk.EventType.BUTTON_RELEASE, 10, 20)):
                event = Gdk.Event.new(event_type)
                event.x, event.y = x, y
                if event_type != Gdk.EventType.MOTION_NOTIFY:
                    event.button = 1
                canvas.emit(signal, event)
            return False

        GLib.idle_add(drag)
        self.assertEqual(portal.select_rectangle(pixbuf, Gtk, Gdk), (10, 20, 30, 40))

        def escape():
            event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
            event.keyval = Gdk.KEY_Escape
            next(w for w in Gtk.Window.list_toplevels() if w.get_visible()).emit("key-press-event", event)
            return False

        GLib.idle_add(escape)
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            portal.select_rectangle(pixbuf, Gtk, Gdk)

    def test_capture_and_repeat_real_png_crop(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "synthetic screen.png"
            pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 200, 100)
            pixbuf.fill(0x336699ff)
            pixbuf.savev(str(source), "png", [], [])
            selected = root / "selected.png"
            repeated = root / "repeat.png"
            from io import StringIO
            geometry = StringIO()
            with patch.object(portal, "screenshot_uri", return_value=source.as_uri()), \
                 patch.object(Gio, "bus_get_sync", return_value=object()), \
                 patch.object(portal, "native_selection", return_value=None), \
                 patch.object(portal, "select_rectangle", return_value=(10, 20, 30, 40)) as selector:
                with patch.object(sys, "argv", ["portal", "select", "--geometry", "unused", "--output", str(selected)]), \
                     patch.object(sys, "stdout", geometry):
                    portal.main()
                state = geometry.getvalue().strip()
                self.assertEqual(json.loads(state)["rectangle"], [10, 20, 30, 40])
                with patch.object(sys, "argv", ["portal", "repeat", "--geometry", state, "--output", str(repeated)]):
                    portal.main()
                self.assertEqual(selector.call_count, 1)
            result = GdkPixbuf.Pixbuf.new_from_file(str(repeated))
            self.assertEqual((result.get_width(), result.get_height()), (30, 40))
            self.assertEqual(bytes(result.get_pixels())[:3], bytes.fromhex("336699"))
            self.assertEqual(selected.read_bytes(), repeated.read_bytes())
            self.assertEqual(list(root.glob(".tinyshot-*")), [])


if __name__ == "__main__":
    unittest.main()
