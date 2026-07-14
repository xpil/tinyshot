#!/usr/bin/env bash
set -euo pipefail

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

  TINYSHOT_TEST_MAIM_ARGS="$tmp_dir/maim-args" \
  TINYSHOT_TEST_XCLIP_ARGS="$tmp_dir/xclip-args" \
  TINYSHOT_TEST_CLIPBOARD="$tmp_dir/clipboard" \
  XDG_CACHE_HOME="$cache_dir" \
  PATH="$bin_dir:$PATH" \
    "$ROOT_DIR/tinyshot-select"

  assert_eq "800x600+10+20" "$(cat "$cache_dir/tinyshot-geometry")" "select stores geometry"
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

  set +e
  output="$(PATH="$bin_dir" "$ROOT_DIR/tinyshot-select" 2>&1)"
  status=$?
  set -e

  assert_eq "127" "$status" "select exits when dependencies are missing"
  assert_eq $'tinyshot-select: missing required command(s): slop maim xclip\nInstall the missing dependencies and try again.' "$output" "select explains missing dependencies"
}

test_repeat_uses_saved_geometry() {
  local tmp_dir bin_dir cache_dir
  tmp_dir="$(mktemp -d)"
  bin_dir="$tmp_dir/bin"
  cache_dir="$tmp_dir/cache"
  mkdir -p "$bin_dir" "$cache_dir"
  make_stubs "$bin_dir"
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

test_select_stores_geometry_and_copies_screenshot
test_select_saves_screenshot_file
test_select_reports_missing_dependencies
test_repeat_uses_saved_geometry
test_repeat_saves_screenshot_file
test_repeat_fails_without_saved_geometry

printf 'ok - tinyshot scripts\n'
