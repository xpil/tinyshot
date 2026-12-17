#!/usr/bin/env bash
set -euo pipefail

export XDG_CURRENT_DESKTOP=sway
export TINYSHOT_BACKEND=x11

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

assert_eq() {
  local expected="$1"
  local actual="$2"
  local message="$3"

  if [[ "$expected" != "$actual" ]]; then
    printf 'not ok - %s\nexpected: %s\nactual: %s\n' "$message" "$expected" "$actual" >&2
    exit 1
  fi
}

assert_file_matches() {
  local file="$1"
  local pattern="$2"
  local message="$3"

  if [[ ! "$file" =~ $pattern ]]; then
    printf 'not ok - %s\nfile: %s\npattern: %s\n' "$message" "$file" "$pattern" >&2
    exit 1
  fi
}

make_stubs() {
  local bin_dir="$1"

  cat >"$bin_dir/slop" <<'EOF'
#!/usr/bin/env bash
if [[ -n "${TINYSHOT_TEST_SLOP_ARGS:-}" ]]; then
  printf '%s\n' "$*" >"$TINYSHOT_TEST_SLOP_ARGS"
fi
printf '800x600+10+20\n'
EOF

  cat >"$bin_dir/maim" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >"$TINYSHOT_TEST_MAIM_ARGS"
printf 'png-bytes'
EOF

  cat >"$bin_dir/xclip" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >"$TINYSHOT_TEST_XCLIP_ARGS"
cat >"$TINYSHOT_TEST_CLIPBOARD"
EOF

  chmod +x "$bin_dir/slop" "$bin_dir/maim" "$bin_dir/xclip"
}

test_select_stores_geometry_and_copies_screenshot() {
  local tmp_dir bin_dir cache_dir
  tmp_dir="$(mktemp -d)"
  bin_dir="$tmp_dir/bin"
  cache_dir="$tmp_dir/cache"
  mkdir -p "$bin_dir" "$cache_dir"
  make_stubs "$bin_dir"
  export HOME="$tmp_dir/home"

  TINYSHOT_TEST_MAIM_ARGS="$tmp_dir/maim-args" \
  TINYSHOT_TEST_XCLIP_ARGS="$tmp_dir/xclip-args" \
  TINYSHOT_TEST_SLOP_ARGS="$tmp_dir/slop-args" \
  TINYSHOT_TEST_CLIPBOARD="$tmp_dir/clipboard" \
  XDG_CACHE_HOME="$cache_dir" \
  PATH="$bin_dir:$PATH" \
    "$ROOT_DIR/tinyshot-select"

  assert_eq "800x600+10+20" "$(cat "$cache_dir/tinyshot-geometry")" "select stores geometry"
  assert_eq "--noopengl -f %wx%h+%x+%y" "$(cat "$tmp_dir/slop-args")" "select disables slop OpenGL"
  assert_eq "-u -g 800x600+10+20" "$(cat "$tmp_dir/maim-args")" "select passes geometry to maim"
  assert_eq "-selection clipboard -t image/png" "$(cat "$tmp_dir/xclip-args")" "select targets png clipboard"
  assert_eq "png-bytes" "$(cat "$tmp_dir/clipboard")" "select pipes image data"
}

test_select_saves_screenshot_file() {
  local tmp_dir bin_dir cache_dir screenshot_dir screenshot_file
  tmp_dir="$(mktemp -d)"
  bin_dir="$tmp_dir/bin"
  cache_dir="$tmp_dir/cache"
  mkdir -p "$bin_dir" "$cache_dir"
  make_stubs "$bin_dir"
  export HOME="$tmp_dir/home"

  TINYSHOT_TEST_MAIM_ARGS="$tmp_dir/maim-args" \
  TINYSHOT_TEST_XCLIP_ARGS="$tmp_dir/xclip-args" \
  TINYSHOT_TEST_CLIPBOARD="$tmp_dir/clipboard" \
  XDG_CACHE_HOME="$cache_dir" \
  HOME="$tmp_dir/home" \
  PATH="$bin_dir:$PATH" \
    "$ROOT_DIR/tinyshot-select"

  screenshot_dir="$tmp_dir/home/Pictures/Screenshots"
  screenshot_file="$(find "$screenshot_dir" -maxdepth 1 -type f -name '*.png' -print 2>/dev/null || true)"

  assert_file_matches "$(basename "$screenshot_file")" '^tinyshot-[0-9]{8}-[0-9]{6}-[0-9]{3}\.png$' "select uses timestamped screenshot filename"
  assert_eq "png-bytes" "$(cat "$screenshot_file")" "select saves image data"
}

test_select_reports_missing_dependencies() {
  local tmp_dir bin_dir output status
  tmp_dir="$(mktemp -d)"
  bin_dir="$tmp_dir/bin"
  mkdir -p "$bin_dir"
  ln -s /usr/bin/bash "$bin_dir/bash"
  ln -s /usr/bin/dirname "$bin_dir/dirname"

  set +e
  output="$(PATH="$bin_dir" "$ROOT_DIR/tinyshot-select" 2>&1)"
  status=$?
  set -e

  assert_eq "127" "$status" "select exits when dependencies are missing"
  assert_eq $'tinyshot-select: missing required command(s): slop maim xclip flock\nInstall the missing dependencies and try again.' "$output" "select explains missing dependencies"
}

test_repeat_uses_saved_geometry() {
  local tmp_dir bin_dir cache_dir
  tmp_dir="$(mktemp -d)"
  bin_dir="$tmp_dir/bin"
  cache_dir="$tmp_dir/cache"
  mkdir -p "$bin_dir" "$cache_dir"
  make_stubs "$bin_dir"
  export HOME="$tmp_dir/home"
  printf '320x240+5+6\n' >"$cache_dir/tinyshot-geometry"

  TINYSHOT_TEST_MAIM_ARGS="$tmp_dir/maim-args" \
  TINYSHOT_TEST_XCLIP_ARGS="$tmp_dir/xclip-args" \
  TINYSHOT_TEST_CLIPBOARD="$tmp_dir/clipboard" \
  XDG_CACHE_HOME="$cache_dir" \
  PATH="$bin_dir:$PATH" \
    "$ROOT_DIR/tinyshot-repeat"

  assert_eq "-u -g 320x240+5+6" "$(cat "$tmp_dir/maim-args")" "repeat passes saved geometry to maim"
  assert_eq "-selection clipboard -t image/png" "$(cat "$tmp_dir/xclip-args")" "repeat targets png clipboard"
  assert_eq "png-bytes" "$(cat "$tmp_dir/clipboard")" "repeat pipes image data"
}

test_repeat_saves_screenshot_file() {
  local tmp_dir bin_dir cache_dir screenshot_dir screenshot_file
  tmp_dir="$(mktemp -d)"
  bin_dir="$tmp_dir/bin"
  cache_dir="$tmp_dir/cache"
  mkdir -p "$bin_dir" "$cache_dir"
  make_stubs "$bin_dir"
  export HOME="$tmp_dir/home"
  printf '320x240+5+6\n' >"$cache_dir/tinyshot-geometry"

  TINYSHOT_TEST_MAIM_ARGS="$tmp_dir/maim-args" \
  TINYSHOT_TEST_XCLIP_ARGS="$tmp_dir/xclip-args" \
  TINYSHOT_TEST_CLIPBOARD="$tmp_dir/clipboard" \
  XDG_CACHE_HOME="$cache_dir" \
  HOME="$tmp_dir/home" \
  PATH="$bin_dir:$PATH" \
    "$ROOT_DIR/tinyshot-repeat"

  screenshot_dir="$tmp_dir/home/Pictures/Screenshots"
  screenshot_file="$(find "$screenshot_dir" -maxdepth 1 -type f -name '*.png' -print 2>/dev/null || true)"

  assert_file_matches "$(basename "$screenshot_file")" '^tinyshot-[0-9]{8}-[0-9]{6}-[0-9]{3}\.png$' "repeat uses timestamped screenshot filename"
  assert_eq "png-bytes" "$(cat "$screenshot_file")" "repeat saves image data"
}

test_repeat_fails_without_saved_geometry() {
  local tmp_dir bin_dir cache_dir output status
  tmp_dir="$(mktemp -d)"
  bin_dir="$tmp_dir/bin"
  cache_dir="$tmp_dir/cache"
  mkdir -p "$bin_dir" "$cache_dir"
  make_stubs "$bin_dir"
  export HOME="$tmp_dir/home"

  set +e
  output="$(
    TINYSHOT_TEST_MAIM_ARGS="$tmp_dir/maim-args" \
    TINYSHOT_TEST_XCLIP_ARGS="$tmp_dir/xclip-args" \
    TINYSHOT_TEST_CLIPBOARD="$tmp_dir/clipboard" \
    XDG_CACHE_HOME="$cache_dir" \
    PATH="$bin_dir:$PATH" \
      "$ROOT_DIR/tinyshot-repeat" 2>&1
  )"
  status=$?
  set -e

  assert_eq "1" "$status" "repeat exits nonzero without geometry"
  assert_eq "tinyshot-repeat: no saved geometry found at $cache_dir/tinyshot-geometry" "$output" "repeat explains missing geometry"
}


test_wayland_backend() (
  local tmp_dir
  tmp_dir="$(mktemp -d)"
  trap 'rm -rf "$tmp_dir"' EXIT
  export HOME="$tmp_dir/home" XDG_CACHE_HOME="$tmp_dir/cache"
  export TINYSHOT_BACKEND=auto XDG_SESSION_TYPE=wayland DISPLAY=:0
  export TINYSHOT_TEST_CLIPBOARD="$tmp_dir/clipboard"
  export TINYSHOT_TEST_MAIM_ARGS="$tmp_dir/grim-args"
  export TINYSHOT_TEST_XCLIP_ARGS="$tmp_dir/wl-copy-args"
  mkdir -p "$tmp_dir/bin" "$XDG_CACHE_HOME"
  export PATH="$tmp_dir/bin:$PATH"
  cat >"$tmp_dir/bin/slurp" <<'EOF'
#!/usr/bin/env bash
[[ "${CANCEL_SELECTION:-0}" == 0 ]] || exit 1
printf '10,20 800x600\n'
EOF
  cat >"$tmp_dir/bin/grim" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >"$TINYSHOT_TEST_MAIM_ARGS"
[[ "${FAIL_CAPTURE:-0}" == 0 ]] || exit 1
printf 'wayland-png'
EOF
  cat >"$tmp_dir/bin/wl-copy" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >"$TINYSHOT_TEST_XCLIP_ARGS"
cat >"$TINYSHOT_TEST_CLIPBOARD"
EOF
  # Catch any accidental X11 fallback even when DISPLAY is present.
  for cmd in slop maim xclip; do
    printf '#!/usr/bin/env bash\nexit 99\n' >"$tmp_dir/bin/$cmd"
  done
  chmod +x "$tmp_dir/bin/"*
  printf '320x240+5+6\n' >"$XDG_CACHE_HOME/tinyshot-geometry"
  "$ROOT_DIR/tinyshot-select"
  assert_eq '10,20 800x600' "$(cat "$XDG_CACHE_HOME/tinyshot-geometry-wayland")" 'Wayland stores separate geometry'
  assert_eq '320x240+5+6' "$(cat "$XDG_CACHE_HOME/tinyshot-geometry")" 'Wayland preserves X11 geometry'
  assert_eq '-g 10,20 800x600 -' "$(cat "$tmp_dir/grim-args")" 'Wayland captures selected rectangle without cursor'
  assert_eq '--type image/png' "$(cat "$tmp_dir/wl-copy-args")" 'Wayland copies PNG'
  assert_eq 'wayland-png' "$(cat "$tmp_dir/clipboard")" 'Wayland clipboard receives image'
  local files=("$HOME/Pictures/Screenshots/"*.png)
  assert_eq 'wayland-png' "$(cat "${files[0]}")" 'Wayland saves PNG'
  local status=0 output
  output="$(CANCEL_SELECTION=1 "$ROOT_DIR/tinyshot-select" 2>&1)" || status=$?
  assert_eq 1 "$status" 'cancelled Wayland selection fails'
  assert_eq '10,20 800x600' "$(cat "$XDG_CACHE_HOME/tinyshot-geometry-wayland")" 'cancellation preserves previous selection'
  status=0
  output="$(FAIL_CAPTURE=1 "$ROOT_DIR/tinyshot-select" 2>&1)" || status=$?
  assert_eq 1 "$status" 'failed Wayland selection capture fails'
  assert_eq '10,20 800x600' "$(cat "$XDG_CACHE_HOME/tinyshot-geometry-wayland")" 'failed capture preserves previous selection'
  # Repeat needs neither slurp nor any X11 tool.
  rm "$tmp_dir/bin/slurp"
  printf '30,40 200x100\n' >"$XDG_CACHE_HOME/tinyshot-geometry-wayland"
  "$ROOT_DIR/tinyshot-repeat"
  assert_eq '-g 30,40 200x100 -' "$(cat "$tmp_dir/grim-args")" 'Wayland repeats saved region'
  status=0
  output="$(FAIL_CAPTURE=1 "$ROOT_DIR/tinyshot-repeat" 2>&1)" || status=$?
  assert_eq 1 "$status" 'unsupported Wayland capture fails'
  [[ "$output" == *'compositor must support grim'* ]]
  status=0
  ln -s /usr/bin/bash "$tmp_dir/bin/bash"
  ln -s /usr/bin/dirname "$tmp_dir/bin/dirname"
  output="$(PATH="$tmp_dir/bin" "$ROOT_DIR/tinyshot-select" 2>&1)" || status=$?
  assert_eq 127 "$status" 'Wayland select requires slurp'
  [[ "$output" == *'missing required command(s): slurp'* ]]
  rm "$XDG_CACHE_HOME/tinyshot-geometry-wayland"
  status=0
  output="$("$ROOT_DIR/tinyshot-repeat" 2>&1)" || status=$?
  assert_eq 1 "$status" 'Wayland repeat does not reuse X11 geometry'
)

test_detection_and_override() (
  local tmp_dir
  tmp_dir="$(mktemp -d)"
  trap 'rm -rf "$tmp_dir"' EXIT
  mkdir -p "$tmp_dir/bin"
  make_stubs "$tmp_dir/bin"
  export HOME="$tmp_dir/home" XDG_CACHE_HOME="$tmp_dir/cache"
  export PATH="$tmp_dir/bin:$PATH"
  export TINYSHOT_TEST_MAIM_ARGS="$tmp_dir/maim-args"
  export TINYSHOT_TEST_XCLIP_ARGS="$tmp_dir/xclip-args"
  export TINYSHOT_TEST_CLIPBOARD="$tmp_dir/clipboard"
  TINYSHOT_BACKEND=auto XDG_SESSION_TYPE=x11 WAYLAND_DISPLAY=wayland-0 "$ROOT_DIR/tinyshot-select"
  TINYSHOT_BACKEND=x11 XDG_SESSION_TYPE=wayland "$ROOT_DIR/tinyshot-repeat"
  assert_eq '-u -g 800x600+10+20' "$(cat "$tmp_dir/maim-args")" 'explicit X11 override works in Wayland session'
  local status=0
  TINYSHOT_BACKEND=invalid "$ROOT_DIR/tinyshot-select" >/dev/null 2>&1 || status=$?
  assert_eq 2 "$status" 'invalid backend rejected'
)

test_gnome_portal_backend() (
  local tmp_dir
  tmp_dir="$(mktemp -d)"
  trap 'rm -rf "$tmp_dir"' EXIT
  export HOME="$tmp_dir/home" XDG_CACHE_HOME="$tmp_dir/cache"
  export TINYSHOT_BACKEND=auto XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=ubuntu:GNOME
  export TINYSHOT_TEST_CLIPBOARD="$tmp_dir/clipboard"
  export TINYSHOT_TEST_PORTAL_LOG="$tmp_dir/portal-log"
  mkdir -p "$tmp_dir/bin" "$XDG_CACHE_HOME"
  export PATH="$tmp_dir/bin:$PATH"
  cat >"$tmp_dir/bin/python3" <<'EOF'
#!/usr/bin/env bash
shift # helper path
printf '%s\n' "$*" >>"$TINYSHOT_TEST_PORTAL_LOG"
mode="$1"
[[ "$mode" != check ]] || exit 0
[[ "${PORTAL_FAIL:-0}" == 0 ]] || exit 1
shift
while (($#)); do
  case "$1" in
    --geometry) geometry="$2"; shift 2 ;;
    --output) output="$2"; shift 2 ;;
  esac
done
printf 'portal-png' >"$output"
if [[ "$mode" == select ]]; then
  printf '{"image_size":[200,100],"rectangle":[10,20,30,40]}\n'
else
  [[ "$geometry" == '{"image_size":[200,100],"rectangle":[10,20,30,40]}' ]]
fi
EOF
  cat >"$tmp_dir/bin/wl-copy" <<'EOF'
#!/usr/bin/env bash
[[ "$*" == '--type image/png' ]] || exit 1
[[ "${CLIPBOARD_FAIL:-0}" == 0 ]] || exit 1
cat >"$TINYSHOT_TEST_CLIPBOARD"
EOF
  for cmd in slop slurp maim grim xclip; do
    printf '#!/usr/bin/env bash\nexit 99\n' >"$tmp_dir/bin/$cmd"
  done
  chmod +x "$tmp_dir/bin/"*
  "$ROOT_DIR/tinyshot-select"
  assert_eq 'portal-png' "$(cat "$tmp_dir/clipboard")" 'GNOME selects and copies through portal'
  local state
  state="$(cat "$XDG_CACHE_HOME/tinyshot-geometry-portal")"
  assert_eq '{"image_size":[200,100],"rectangle":[10,20,30,40]}' "$state" 'portal stores pixel crop separately'
  "$ROOT_DIR/tinyshot-repeat"
  assert_eq 'portal-png' "$(cat "$tmp_dir/clipboard")" 'GNOME repeats and copies through portal'
  local status=0
  PORTAL_FAIL=1 "$ROOT_DIR/tinyshot-select" >/dev/null 2>&1 || status=$?
  assert_eq 1 "$status" 'portal failure propagates'
  assert_eq "$state" "$(cat "$XDG_CACHE_HOME/tinyshot-geometry-portal")" 'portal failure keeps prior region'
  status=0
  CLIPBOARD_FAIL=1 "$ROOT_DIR/tinyshot-select" >/dev/null 2>&1 || status=$?
  assert_eq 1 "$status" 'portal clipboard failure propagates'
  assert_eq "$state" "$(cat "$XDG_CACHE_HOME/tinyshot-geometry-portal")" 'clipboard failure keeps prior region'
)

test_kde_detection() (
  local tmp_dir
  tmp_dir="$(mktemp -d)"
  trap 'rm -rf "$tmp_dir"' EXIT
  mkdir -p "$tmp_dir/bin" "$tmp_dir/cache"
  cat >"$tmp_dir/bin/kscreen-doctor" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
  cat >"$tmp_dir/bin/flock" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
  cat >"$tmp_dir/bin/python3" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
  cat >"$tmp_dir/bin/wl-copy" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
  cat >"$tmp_dir/bin/slurp" <<'EOF'
#!/usr/bin/env bash
printf '10,20 800x600\n'
EOF
  chmod +x "$tmp_dir/bin/"*
  HOME="$tmp_dir/home" XDG_CACHE_HOME="$tmp_dir/cache" PATH="$tmp_dir/bin:/usr/bin:/bin" \
    XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=KDE TINYSHOT_BACKEND=auto \
    bash -c 'source "$1/tinyshot-common.bash"; [[ "$backend" == kde-portal ]] && [[ "$geometry_file" == "$XDG_CACHE_HOME/tinyshot-geometry-kde-portal" ]]' _ "$ROOT_DIR"
)

test_concurrent_invocations() (
  local tmp_dir status=0 output
  tmp_dir="$(mktemp -d)"
  trap 'rm -rf "$tmp_dir"' EXIT
  export HOME="$tmp_dir/home" XDG_CACHE_HOME="$tmp_dir/cache"
  mkdir -p "$tmp_dir/bin" "$XDG_CACHE_HOME"
  make_stubs "$tmp_dir/bin"
  export PATH="$tmp_dir/bin:$PATH"
  export TINYSHOT_TEST_MAIM_ARGS="$tmp_dir/maim-args"
  export TINYSHOT_TEST_XCLIP_ARGS="$tmp_dir/xclip-args"
  export TINYSHOT_TEST_CLIPBOARD="$tmp_dir/clipboard"
  printf '320x240+5+6\n' >"$XDG_CACHE_HOME/tinyshot-geometry"
  exec {held_lock}>"$XDG_CACHE_HOME/tinyshot.lock"
  flock -n "$held_lock"
  for command in tinyshot-select tinyshot-repeat; do
    status=0
    output="$("$ROOT_DIR/$command" 2>&1)" || status=$?
    assert_eq 1 "$status" "$command rejects concurrent invocation"
    [[ "$output" == *'another Tinyshot invocation is running'* ]]
    [[ ! -e "$tmp_dir/maim-args" && ! -e "$tmp_dir/clipboard" ]]
    assert_eq '320x240+5+6' "$(cat "$XDG_CACHE_HOME/tinyshot-geometry")" 'lock contention preserves geometry'
  done
  flock -u "$held_lock"
  exec {held_lock}>&-
  "$ROOT_DIR/tinyshot-repeat"
  "$ROOT_DIR/tinyshot-select"
  assert_eq '800x600+10+20' "$(cat "$XDG_CACHE_HOME/tinyshot-geometry")" 'completed invocation releases lock'
  # Model clipboard ownership continuing in a background process.
  export TINYSHOT_TEST_CLIPBOARD_PID="$tmp_dir/clipboard-pid"
  cat >"$tmp_dir/bin/xclip" <<'EOF'
#!/usr/bin/env bash
cat >"$TINYSHOT_TEST_CLIPBOARD"
sleep 30 </dev/null >/dev/null 2>&1 &
printf '%s\n' "$!" >"$TINYSHOT_TEST_CLIPBOARD_PID"
EOF
  trap '[[ ! -f "$tmp_dir/clipboard-pid" ]] || kill "$(cat "$tmp_dir/clipboard-pid")" 2>/dev/null || true; rm -rf "$tmp_dir"' EXIT
  "$ROOT_DIR/tinyshot-repeat"
  exec {held_lock}>"$XDG_CACHE_HOME/tinyshot.lock"
  flock -n "$held_lock"
  assert_eq 'png-bytes' "$(cat "$tmp_dir/clipboard")" 'background clipboard still receives PNG'
  flock -u "$held_lock"
  exec {held_lock}>&-
)

test_select_version_option() {
  local output status
  set +e
  output="$("$ROOT_DIR/tinyshot-select" --version 2>&1)"
  status=$?
  set -e

  assert_eq "0" "$status" "select exits with status 0 when --version is used"
  assert_eq "tinyshot-select $(<"$ROOT_DIR/VERSION")" "$output" "select outputs version from VERSION"

  local tmp_dir
  tmp_dir="$(mktemp -d)"
  cp "$ROOT_DIR/tinyshot-select" "$tmp_dir/tinyshot-select"
  printf '9.8.7\n' >"$tmp_dir/VERSION"
  output="$(TINYSHOT_BACKEND=invalid "$tmp_dir/tinyshot-select" --version)"
  assert_eq "tinyshot-select 9.8.7" "$output" "select reads installed VERSION without initializing a backend"
  rm -rf "$tmp_dir"
}

test_select_version_option
test_concurrent_invocations
test_select_stores_geometry_and_copies_screenshot
test_select_saves_screenshot_file
test_select_reports_missing_dependencies
test_repeat_uses_saved_geometry
test_repeat_saves_screenshot_file
test_repeat_fails_without_saved_geometry

test_wayland_backend
test_detection_and_override
test_gnome_portal_backend
test_kde_detection

printf 'ok - tinyshot scripts\n'

