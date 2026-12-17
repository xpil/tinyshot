# tinyshot

Two small Bash scripts for saving rectangular screenshots and copying them to the clipboard,
with automatic X11 / Wayland backend selection.

## Dependencies

- All backends: `flock` (normally provided by `util-linux`).
- X11: `slop`, `maim`, `xclip`
- GNOME Wayland / portal: `python3`, PyGObject/GTK 3, `wl-copy`, and a working
  screenshot portal (normally provided by the desktop).
- Other compatible Wayland compositors: `slurp`, `grim`, `wl-copy`.
- KDE Plasma Wayland: `slurp`, `kscreen-doctor`, Python GTK/portal dependencies, and `wl-copy`.

On Ubuntu GNOME, install the portal dependencies with:

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 wl-clipboard xdg-desktop-portal xdg-desktop-portal-gnome
```

`wl-copy` is provided by the `wl-clipboard` package. The GNOME backend does not need
`slurp` or `grim`. Only dependencies for the selected backend are checked.

The `grim` backend requires screencopy and layer-shell support, such as on Sway.
It does not work on GNOME. Other desktops with a screenshot portal can use
`TINYSHOT_BACKEND=portal` explicitly.

On KDE Plasma Wayland, automatic detection uses slurp over the live desktop,
then captures through the screenshot portal and crops the returned image. `grim`
is not used. `kscreen-doctor` supplies logical output positions, sizes, and scale
metadata. The intermediate portal screenshot is decoded in memory and never saved
as a full-screen image. KDE selection geometry is saved separately; repeat checks
that the output layout and captured dimensions still match. Slurp reports global
logical coordinates, including negative monitor origins. Tinyshot maps those
coordinates to the portal composite using its pixel dimensions and KScreen's
logical desktop bounds, with outward rounding. This handles uniform integer and
fractional scaling; KWin's screenshot portal does not publish per-monitor pixel
placement for mixed-scale composites, so verify crop edges manually in those
setups.

## Usage

Keep `tinyshot-common.bash`, `tinyshot-portal.py`, and `VERSION` alongside both
executable scripts, including when installing them elsewhere. Update `VERSION` when
releasing a new version; `tinyshot-select --version` reads it without requiring a
working screenshot backend.

Select an area, save the screenshot, copy it to the clipboard, and save its geometry:

```bash
./tinyshot-select
```

Repeat the last selected area without selecting again, saving and copying a new screenshot:

```bash
./tinyshot-repeat
```

Each screenshot is saved to `$HOME/Pictures/Screenshots` with a filename like
`tinyshot-YYYYmmDD-HHMMSS-CCC.png`, where `CCC` is milliseconds. The X11 and
`grim` backends omit the cursor; the portal controls cursor behavior on GNOME.
A failed capture removes its output file. A clipboard failure leaves the saved image
but exits with an error. A cancelled selection or unsuccessful command leaves the
previous saved geometry intact. Select and repeat share a nonblocking lock at
`${XDG_CACHE_HOME:-$HOME/.cache}/tinyshot.lock`; simultaneous invocations exit with
a diagnostic. The lock is released when the command exits; keep the lock file in place.

## GNOME selection and repeat

Install the optional GNOME 50 selection extension from the repository root:

```bash
mkdir -p "${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions"
cp -r gnome-extension/tinyshot@tinyshot.local "${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/"
```

Log out and back in so Shell discovers the extension, then enable it:

```bash
gnome-extensions enable tinyshot@tinyshot.local
```

Your existing keyboard shortcuts keep working. Invoke `tinyshot-select`, drag on
the actual desktop, and release. GNOME's own rubberband selector fades out, then
Tinyshot captures through the existing portal, saves the crop and copies it.
Escape cancels without capturing or replacing the saved rectangle. The extension
exports only selection and layout metadata, adds no shortcuts, and runs inside
Shell without a separate daemon. Other session-bus clients can request selection
while it is enabled; every request requires an on-screen gesture. Locked sessions,
lockdown, and concurrent selections are rejected. Disable with
`gnome-extensions disable tinyshot@tinyshot.local`.

`TINYSHOT_SELECTOR=auto` (default) uses the extension when available, otherwise
prints a diagnostic and uses the existing GTK image selector. Use
`TINYSHOT_SELECTOR=native` to require direct selection or `TINYSHOT_SELECTOR=gtk`
to force compatibility mode. Cancellation, busy state, timeout, invalid geometry,
and mapping errors never silently open another selector. The GTK fallback captures
before selection and retains its scaled preview workflow.

Portal permission handling is unchanged: allow capture if GNOME asks. Tinyshot
cannot bypass that dialog. Use the entire screen if a portal offers capture choices.
`tinyshot-repeat` captures and crops without selecting. Native selections also
record stage size, capture scale, and monitor positions/sizes/scales; repeat rejects
layout changes, including changes that leave the PNG dimensions unchanged. Keep
the extension enabled to validate and repeat native selections. Older GTK geometry
remains readable. Select again after changing monitor arrangement or scaling.

Coordinates are converted from Shell stage units to the full-screen portal PNG
using Mutter's reported capture scale, with outward rounding at crop edges. GNOME
composites mixed-scale monitors into one image at the maximum intersecting stage
view scale; this is not necessarily an individual monitor's physical resolution.
The image dimensions must match Mutter's predicted dimensions. A different portal
mapping is rejected explicitly; use the GTK fallback in that case. Monitor gaps
can be included in a cross-monitor rectangle, as in a full-desktop screenshot.

### Investigation and limitations

GNOME 50's [Screenshot service implementation](https://github.com/GNOME/gnome-shell/blob/50.0/js/ui/screenshot.js)
checks `SelectArea` callers against the media-key service and GNOME portal backend.
There is no supported per-app authorization mechanism for this method. Owning
another service's name or enabling Shell unsafe mode is not used. Moreover, its
returned coordinates are divided by the theme scale and cannot simply be treated
as portal pixels. The built-in interactive screenshot API opens capture controls
and returns a captured file, not a selection-only rectangle.

The extension reuses Shell's exported `SelectArea` class directly and queries
[Mutter's capture mapping](https://github.com/GNOME/mutter/blob/50.0/clutter/clutter/clutter-stage.c).
[Wayshot's bridge](https://github.com/Savalinn/Wayshot/blob/main/data/gnome-shell-extension/wayshot%40local/extension.js)
was examined for the in-Shell D-Bus architecture; its capture engine is not used.
No global screenshot restrictions or system D-Bus policies are changed. These
Shell APIs are internal: the extension declares GNOME 50 only and may need updates
for later versions. Automated mocks do not establish desktop compatibility.

### Manual verification on Ubuntu 26.04 / GNOME 50

1. Install dependencies and enable the extension above. Run
   `TINYSHOT_SELECTOR=native ./tinyshot-select` (or use your existing shortcut).
   Drag in both directions; verify automatic PNG saving and paste into an image
   application, with no rubberband in the image and no preview or capture buttons.
2. Note the portal geometry file contents, invoke select and press Escape. Verify
   unchanged geometry and no new PNG. Repeat with an idle click and interrupted
   drag; invalid selection must not replace the previous geometry.
3. Run `./tinyshot-repeat`; verify the same region with fresh desktop content and
   no selection UI. Test portal denial and clipboard failure; previous geometry
   must survive.
4. Repeat selection near each monitor edge and across monitors at 100%, 200%,
   fractional scaling, and mixed scaling. Check crop edges against desktop content.
   Rearrange monitors or change scaling; native repeat must ask for a new selection.
5. Disable the extension; auto mode must open the GTK fallback, and native mode
   must fail clearly. Re-enable it and test Escape, concurrent invocations, and
   extension disable while selecting for a released desktop grab and a completed
   cancelled request. Leave a selection idle for 300 seconds and verify the same
   cleanup, then start another selection. Remove the extension after saving a
   native region; repeat must fail before capture and preserve the saved region.

## Backend selection and saved regions

By default, `XDG_SESSION_TYPE` selects `x11` or `wayland`. If that variable does not
identify either session type, a nonempty `WAYLAND_DISPLAY` selects Wayland; otherwise
X11 is used. In a Wayland session, a GNOME entry in `XDG_CURRENT_DESKTOP` selects
the portal backend; otherwise the `grim` backend is selected. `DISPLAY` being set
in a Wayland session does not select X11.

Override detection with `TINYSHOT_BACKEND=auto`, `x11`, `wayland` (grim), or
`portal`, for example:

```bash
TINYSHOT_BACKEND=x11 ./tinyshot-select
TINYSHOT_BACKEND=x11 ./tinyshot-repeat
```

The X11 geometry remains at `${XDG_CACHE_HOME:-$HOME/.cache}/tinyshot-geometry`,
so existing X11 selections continue to work. Wayland geometry is stored separately
at `${XDG_CACHE_HOME:-$HOME/.cache}/tinyshot-geometry-wayland`, and portal geometry
at `${XDG_CACHE_HOME:-$HOME/.cache}/tinyshot-geometry-portal`. Each backend repeats
its own last selection. Select again after changing monitor layout or scaling.

## Tests

```bash
bash tests/tinyshot-tests.bash
/usr/bin/python3 tests/portal-tests.py
gjs tests/extension-tests.js
```

Tests use stub desktop tools, a fake portal connection, synthetic PNGs, and isolated
screenshot directories; they do not capture the real desktop or modify the system
clipboard. Python tests require the portal Python dependencies. The extension lifecycle test
requires `gjs` and mocks Shell actors and D-Bus; it does not run in a real Shell. To include GTK
selector tests, run them on an isolated display (for example,
`TINYSHOT_TEST_GUI=1 xvfb-run -a /usr/bin/python3 tests/portal-tests.py` with `xvfb` installed).

For KDE Wayland manual checks: run `./tinyshot-select`, drag in both directions,
and confirm the selector overlays the live desktop and disappears before the
portal capture. Verify the saved PNG contains only the selection, paste into an
image application to inspect clipboard contents, and run `./tinyshot-repeat` to
capture fresh content from the same region. Check edges against known desktop
features at 200% and fractional scaling; with multiple monitors, include negative
offsets, mixed scales, and a selection crossing a monitor boundary. Cancel with
Escape and confirm no capture or geometry update. Confirm no full-screen PNG is
created in the screenshot folder or left behind in temporary storage.
