#!/usr/bin/env python3
"""Portal screenshot capture and selection in captured-image pixel coordinates."""
import argparse
import json
import math
import os
from pathlib import Path
import sys
import uuid
import subprocess
import re


def bindings():
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gio, GLib, Gtk, Gdk, GdkPixbuf
        return Gio, GLib, Gtk, Gdk, GdkPixbuf
    except (ImportError, ValueError) as exc:
        raise RuntimeError(
            "portal backend needs python3-gi and gir1.2-gtk-3.0 "
            "(Ubuntu: sudo apt install python3-gi gir1.2-gtk-3.0 wl-clipboard "
            "xdg-desktop-portal xdg-desktop-portal-gnome)"
        ) from exc


def screenshot_uri(bus, Gio, GLib, timeout_seconds=300):
    """Subscribe before requesting capture so an immediate response is not lost."""
    token = "tinyshot_" + uuid.uuid4().hex
    sender = bus.get_unique_name()[1:].replace(".", "_")
    handle = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
    loop = GLib.MainLoop()
    result = []

    def response(_bus, _sender, _path, _interface, _signal, parameters):
        result.append(parameters.unpack())
        loop.quit()

    def subscribe(path):
        return bus.signal_subscribe(
            "org.freedesktop.portal.Desktop", "org.freedesktop.portal.Request",
            "Response", path, None, Gio.DBusSignalFlags.NONE, response,
        )

    subscription = subscribe(handle)
    timer = None
    timed_out = False
    try:
        options = {"handle_token": GLib.Variant("s", token),
                   "interactive": GLib.Variant("b", False)}
        reply = bus.call_sync(
            "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.Screenshot", "Screenshot",
            GLib.Variant("(sa{sv})", ("", options)), GLib.VariantType.new("(o)"),
            Gio.DBusCallFlags.NONE, 30000, None,
        )
        returned_handle = reply.unpack()[0]
        if returned_handle != handle:
            bus.signal_unsubscribe(subscription)
            handle = returned_handle
            subscription = subscribe(handle)

        def timeout():
            nonlocal timed_out
            timed_out = True
            result.append((2, {}))
            loop.quit()
            return False

        if not result:
            timer = GLib.timeout_add_seconds(timeout_seconds, timeout)
            loop.run()
        code, values = result[0]
        if code == 1:
            raise RuntimeError("screenshot permission denied or capture cancelled")
        if code != 0:
            # Close an outstanding request, including after a timeout.
            bus.call("org.freedesktop.portal.Desktop", handle,
                     "org.freedesktop.portal.Request", "Close", None, None,
                     Gio.DBusCallFlags.NONE, 1000, None, None, None)
            raise RuntimeError("screenshot portal failed or timed out")
        uri = values.get("uri")
        if not uri:
            raise RuntimeError("screenshot portal returned no image")
        return uri
    finally:
        if timer is not None:
            # A timeout removes itself; don't remove that source twice.
            if not timed_out:
                GLib.source_remove(timer)
        bus.signal_unsubscribe(subscription)


class NativeUnavailable(RuntimeError):
    pass


def native_call(bus, Gio, GLib, method):
    try:
        reply = bus.call_sync(
            "org.gnome.Shell", "/org/tinyshot/Selection",
            "org.tinyshot.Selection", method, None,
            GLib.VariantType.new("(s)"), Gio.DBusCallFlags.NO_AUTO_START,
            310000 if method == "Select" else 5000, None)
    except GLib.Error as exc:
        name = Gio.DBusError.get_remote_error(exc)
        if name in ("org.freedesktop.DBus.Error.UnknownMethod",
                    "org.freedesktop.DBus.Error.UnknownObject",
                    "org.freedesktop.DBus.Error.UnknownInterface",
                    "org.freedesktop.DBus.Error.ServiceUnknown",
                    "org.freedesktop.DBus.Error.NameHasNoOwner"):
            raise NativeUnavailable("Tinyshot GNOME extension is unavailable") from exc
        raise RuntimeError(f"native selection failed: {exc}") from exc
    return json.loads(reply.unpack()[0])


def native_selection(bus, Gio, GLib):
    preference = os.environ.get("TINYSHOT_SELECTOR", "auto")
    if preference not in ("auto", "native", "gtk"):
        raise RuntimeError("invalid TINYSHOT_SELECTOR (use auto, native, or gtk)")
    if preference == "gtk":
        return None
    try:
        return native_call(bus, Gio, GLib, "Select")
    except NativeUnavailable:
        if preference == "native":
            raise
        print("tinyshot: native selector unavailable; using GTK fallback", file=sys.stderr)
        return None


def native_rectangle(selection, image_size):
    layout = selection["layout"]
    stage = layout.get("stage_size")
    scale = layout.get("scale")
    if (not isinstance(stage, list) or len(stage) != 2 or
            any(type(n) not in (int, float) or not math.isfinite(n) or n <= 0 for n in stage) or
            type(scale) not in (int, float) or not math.isfinite(scale) or scale < 1):
        raise RuntimeError("invalid native screen mapping")
    if (layout.get("image_size") != list(image_size) or
            list(image_size) != [math.floor(n * scale + 0.5) for n in stage]):
        raise RuntimeError("portal image does not match GNOME screen mapping; use TINYSHOT_SELECTOR=gtk")
    rect = selection.get("rectangle")
    validate_geometry({"image_size": stage, "rectangle": rect}, stage)
    x, y, w, h = rect
    left, top = math.floor(x * scale), math.floor(y * scale)
    right = min(image_size[0], math.ceil((x + w) * scale))
    bottom = min(image_size[1], math.ceil((y + h) * scale))
    return validate_geometry({"image_size": list(image_size),
                              "rectangle": [left, top, right-left, bottom-top]}, image_size)


def pixel_rectangle(start, end, preview_size, image_size):
    """Map either drag direction to an inclusive-start, exclusive-end pixel crop."""
    pw, ph = preview_size
    iw, ih = image_size
    x1, x2 = sorted(max(0, min(pw, p[0])) for p in (start, end))
    y1, y2 = sorted(max(0, min(ph, p[1])) for p in (start, end))
    left, top = math.floor(x1 * iw / pw), math.floor(y1 * ih / ph)
    right, bottom = math.ceil(x2 * iw / pw), math.ceil(y2 * ih / ph)
    return left, top, (right - left if x2 > x1 else 0), (bottom - top if y2 > y1 else 0)


def select_rectangle(pixbuf, Gtk, Gdk):
    if not Gtk.init_check()[0]:
        raise RuntimeError("cannot open the display for region selection")
    display = Gdk.Display.get_default()
    monitor = display.get_primary_monitor() or display.get_monitor(0)
    area = monitor.get_workarea()
    iw, ih = pixbuf.get_width(), pixbuf.get_height()
    scale = min(1, area.width * 0.85 / iw, max(100, area.height - 160) / ih)
    pw, ph = max(1, int(iw * scale)), max(1, int(ih * scale))
    window = Gtk.Window(title="Tinyshot — select a region")
    window.set_resizable(False)
    window.set_position(Gtk.WindowPosition.CENTER)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_border_width(8)
    window.add(box)
    box.pack_start(Gtk.Label(label="Drag a rectangle on the captured screen. Escape cancels."), False, False, 0)
    canvas = Gtk.EventBox()
    canvas.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                      Gdk.EventMask.POINTER_MOTION_MASK)
    fixed = Gtk.Fixed()
    fixed.set_size_request(pw, ph)
    canvas.add(fixed)
    from gi.repository import GdkPixbuf
    preview = pixbuf.scale_simple(pw, ph, GdkPixbuf.InterpType.BILINEAR)
    fixed.put(Gtk.Image.new_from_pixbuf(preview), 0, 0)
    outline = Gtk.Frame()
    outline.set_name("tinyshot-selection")
    css = Gtk.CssProvider()
    css.load_from_data(b"#tinyshot-selection { border: 2px solid #00aaff; background: rgba(0,170,255,0.15); }")
    outline.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    fixed.put(outline, 0, 0)
    box.pack_start(canvas, True, True, 0)
    start = []
    selected = []

    def press(_widget, event):
        if event.button == 1:
            start[:] = [event.x, event.y]
            fixed.move(outline, int(event.x), int(event.y))
            outline.set_size_request(1, 1)
            outline.show()
        return True

    def motion(_widget, event):
        if start:
            x1, x2 = sorted((max(0, min(pw, start[0])), max(0, min(pw, event.x))))
            y1, y2 = sorted((max(0, min(ph, start[1])), max(0, min(ph, event.y))))
            fixed.move(outline, int(x1), int(y1))
            outline.set_size_request(max(1, int(x2 - x1)), max(1, int(y2 - y1)))
        return True

    def release(_widget, event):
        if event.button == 1 and start:
            rect = pixel_rectangle(start, (event.x, event.y), (pw, ph), (iw, ih))
            start.clear()
            if rect[2] > 0 and rect[3] > 0:
                selected.append(rect)
                window.destroy()
        return True

    def key(_widget, event):
        if event.keyval == Gdk.KEY_Escape:
            window.destroy()
            return True
        return False

    canvas.connect("button-press-event", press)
    canvas.connect("motion-notify-event", motion)
    canvas.connect("button-release-event", release)
    window.connect("key-press-event", key)
    window.connect("destroy", lambda *_: Gtk.main_quit())
    window.show_all()
    outline.hide()
    Gtk.main()
    if not selected:
        raise RuntimeError("selection cancelled")
    return selected[0]


def validate_geometry(data, image_size):
    if not isinstance(data, dict) or data.get("image_size") != list(image_size):
        raise RuntimeError("screen size changed; run tinyshot-select again")
    rect = data.get("rectangle")
    if (not isinstance(rect, list) or len(rect) != 4 or
            any(type(n) is not int for n in rect)):
        raise RuntimeError("invalid saved region; run tinyshot-select again")
    x, y, w, h = rect
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > image_size[0] or y + h > image_size[1]:
        raise RuntimeError("saved region is outside the screen; run tinyshot-select again")
    return rect


def kde_layout():
    """Read KScreen's logical output geometry and scale metadata."""
    try:
        raw = subprocess.check_output(["kscreen-doctor", "-j"], text=True,
                                     stderr=subprocess.PIPE, timeout=10)
        config = json.loads(raw)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise RuntimeError(f"cannot read KWin output layout: {exc}") from exc
    monitors = []
    for output in config.get("outputs", []):
        if not output.get("enabled") or not output.get("connected"):
            continue
        pos, size, scale = output.get("pos", {}), output.get("size", {}), output.get("scale")
        x, y = pos.get("x"), pos.get("y")
        pixel_w, pixel_h = size.get("width"), size.get("height")
        if any(type(n) not in (int, float) or not math.isfinite(n)
               for n in (x, y, pixel_w, pixel_h, scale)) or pixel_w <= 0 or pixel_h <= 0 or scale <= 0:
            raise RuntimeError("invalid KScreen output metadata")
        # kscreen-doctor's JSON `size` is the mode's physical pixel size,
        # while `pos` and slurp's global coordinates are logical desktop units.
        # Convert mode dimensions to logical dimensions before intersecting
        # selections; this matters especially at 200% scaling.
        w, h = pixel_w / scale, pixel_h / scale
        monitors.append({"name": output.get("name"), "x": x, "y": y,
                         "width": w, "height": h, "scale": scale})
    if not monitors:
        raise RuntimeError("KWin reports no enabled displays")
    return monitors


def parse_slurp_geometry(value):
    match = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)\s*", value)
    if not match:
        raise RuntimeError("slurp returned invalid rectangle geometry")
    x, y, w, h = map(float, match.groups())
    if not all(math.isfinite(n) for n in (x, y, w, h)) or w <= 0 or h <= 0:
        raise RuntimeError("slurp returned invalid rectangle geometry")
    return x, y, w, h


def kde_rectangle(selection, monitors, image_size):
    """Map global slurp logical coordinates into the portal composite PNG."""
    x, y, w, h = selection
    if image_size[0] <= 0 or image_size[1] <= 0:
        raise RuntimeError("portal returned an empty screenshot")
    # KWin's Screenshot portal returns the physical desktop bounds. The global
    # PNG origin is the physical position of the top-left-most scaled output.
    # Because independently scaled outputs can have different origins after
    # scaling, compute each monitor's physical placement and map intersections
    # with that monitor individually.
    physical = []
    for monitor in monitors:
        scale = monitor["scale"]
        physical.append({
            **monitor,
            "left": math.floor(monitor["x"] * scale),
            "top": math.floor(monitor["y"] * scale),
            "right": math.ceil((monitor["x"] + monitor["width"]) * scale),
            "bottom": math.ceil((monitor["y"] + monitor["height"]) * scale),
        })
    origin_x = min(m["left"] for m in physical)
    origin_y = min(m["top"] for m in physical)
    expected_w = max(m["right"] for m in physical) - origin_x
    expected_h = max(m["bottom"] for m in physical) - origin_y
    if abs(image_size[0] - expected_w) > len(physical) or abs(image_size[1] - expected_h) > len(physical):
        raise RuntimeError("portal screenshot does not match KScreen physical output layout")

    crop_left, crop_top = image_size[0], image_size[1]
    crop_right = crop_bottom = 0
    covered = False
    for monitor in physical:
        # Slurp geometry and KScreen output geometry are in global logical
        # coordinates. Intersect there, then scale only the local coordinates.
        ix1 = max(x, monitor["x"])
        iy1 = max(y, monitor["y"])
        ix2 = min(x + w, monitor["x"] + monitor["width"])
        iy2 = min(y + h, monitor["y"] + monitor["height"])
        if ix2 <= ix1 or iy2 <= iy1:
            continue
        covered = True
        scale = monitor["scale"]
        px1 = monitor["left"] + math.floor((ix1 - monitor["x"]) * scale) - origin_x
        py1 = monitor["top"] + math.floor((iy1 - monitor["y"]) * scale) - origin_y
        px2 = monitor["left"] + math.ceil((ix2 - monitor["x"]) * scale) - origin_x
        py2 = monitor["top"] + math.ceil((iy2 - monitor["y"]) * scale) - origin_y
        crop_left = min(crop_left, px1)
        crop_top = min(crop_top, py1)
        crop_right = max(crop_right, px2)
        crop_bottom = max(crop_bottom, py2)
    if not covered or crop_right <= crop_left or crop_bottom <= crop_top:
        raise RuntimeError("selected rectangle does not intersect an enabled display")
    rect = [crop_left, crop_top, crop_right - crop_left, crop_bottom - crop_top]
    return validate_geometry({"image_size": list(image_size), "rectangle": rect}, image_size)


def kde_saved_geometry(rectangle, image_size):
    data = {"image_size": list(image_size), "rectangle": rectangle}
    try:
        return validate_geometry(data, image_size)
    except RuntimeError as exc:
        raise RuntimeError("portal screenshot dimensions changed; run tinyshot-select again") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "select", "repeat", "kde-select", "kde-repeat"))
    parser.add_argument("--output")
    parser.add_argument("--geometry")
    parser.add_argument("--selection")
    args = parser.parse_args()
    Gio, GLib, Gtk, Gdk, GdkPixbuf = bindings()
    if args.mode == "check":
        return
    if args.mode in ("kde-select", "kde-repeat"):
        if not args.output or (args.mode == "kde-select" and not args.selection) or (args.mode == "kde-repeat" and not args.geometry):
            parser.error("--output and mode-specific selection/geometry are required")
        layout = kde_layout()
        selection = parse_slurp_geometry(args.selection) if args.mode == "kde-select" else None
        data = json.loads(args.geometry) if args.geometry else None
        if data:
            if data.get("layout") != layout:
                raise RuntimeError("screen layout changed; run tinyshot-select again")
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        uri = screenshot_uri(bus, Gio, GLib)
        stream = Gio.File.new_for_uri(uri).read(None)
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_stream(stream, None)
        finally:
            stream.close(None)
        size = (pixbuf.get_width(), pixbuf.get_height())
        if data and (data.get("image_size") != list(size)):
            raise RuntimeError("portal screenshot dimensions changed; run tinyshot-select again")
        rect = (kde_rectangle(selection, layout, size) if selection is not None else
                kde_saved_geometry(data.get("rectangle"), size))
        output = Path(args.output)
        import tempfile
        fd, temporary = tempfile.mkstemp(prefix=".tinyshot-", suffix=".png", dir=output.parent)
        os.close(fd)
        try:
            pixbuf.new_subpixbuf(*rect).savev(temporary, "png", [], [])
            os.replace(temporary, output)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        result = {"image_size": list(size), "rectangle": list(rect), "layout": layout}
        if args.mode == "kde-select":
            print(json.dumps(result))
        return
    if not args.output or not args.geometry:
        parser.error("--output and --geometry are required")
    # Reject unreadable/corrupt repeat state before asking for capture permission.
    data = json.loads(args.geometry) if args.mode == "repeat" else None
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    selection = native_selection(bus, Gio, GLib) if args.mode == "select" else None
    saved_layout = data.get("native_layout") if isinstance(data, dict) else None
    if saved_layout is not None:
        if native_call(bus, Gio, GLib, "Layout") != saved_layout:
            raise RuntimeError("screen layout changed; run tinyshot-select again")
    uri = screenshot_uri(bus, Gio, GLib)
    stream = Gio.File.new_for_uri(uri).read(None)
    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_stream(stream, None)
    finally:
        stream.close(None)
    size = (pixbuf.get_width(), pixbuf.get_height())
    if selection is not None:
        if native_call(bus, Gio, GLib, "Layout") != selection["layout"]:
            raise RuntimeError("screen layout changed during capture; select again")
        rect = native_rectangle(selection, size)
    else:
        rect = select_rectangle(pixbuf, Gtk, Gdk) if args.mode == "select" else validate_geometry(data, size)
    if saved_layout is not None and native_call(bus, Gio, GLib, "Layout") != saved_layout:
        raise RuntimeError("screen layout changed during capture; select again")
    output = Path(args.output)
    # Write beside the destination, then rename to avoid a partial PNG.
    import tempfile
    fd, temporary = tempfile.mkstemp(prefix=".tinyshot-", suffix=".png", dir=output.parent)
    os.close(fd)
    try:
        pixbuf.new_subpixbuf(*rect).savev(temporary, "png", [], [])
        os.replace(temporary, output)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    if args.mode == "select":
        state = {"image_size": list(size), "rectangle": list(rect)}
        if selection is not None:
            state["native_layout"] = selection["layout"]
        print(json.dumps(state))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"tinyshot: {exc}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("tinyshot: cancelled", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        print(f"tinyshot: portal backend failed: {exc}", file=sys.stderr)
        sys.exit(1)
