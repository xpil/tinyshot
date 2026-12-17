# Shared backend setup; sourced by tinyshot-select and tinyshot-repeat.
desktop="${XDG_CURRENT_DESKTOP:-}"
backend="${TINYSHOT_BACKEND:-auto}"
if [[ "$backend" == auto ]]; then
  case "${XDG_SESSION_TYPE:-}" in
    wayland) backend=wayland ;;
    x11) backend=x11 ;;
    *)
      if [[ -n "${WAYLAND_DISPLAY:-}" ]]; then
        backend=wayland
      else
        backend=x11
      fi
      ;;
  esac
fi

if [[ "${TINYSHOT_BACKEND:-auto}" == auto && "$backend" == wayland && ":${desktop,,}:" == *:gnome:* ]]; then
  backend=portal
fi
if [[ "${TINYSHOT_BACKEND:-auto}" == auto && "$backend" == wayland && ":${desktop,,}:" == *:kde:* ]]; then
  backend=kde-portal
fi

case "$backend" in
  x11) required_commands=(maim xclip) ;;
  wayland) required_commands=(grim wl-copy) ;;
  portal) required_commands=(python3 wl-copy) ;;
  kde-portal) required_commands=(python3 wl-copy kscreen-doctor) ;;
  *)
    printf '%s: invalid TINYSHOT_BACKEND %s (use auto, x11, wayland, or portal)\n' "${0##*/}" "$backend" >&2
    exit 2
    ;;
esac
required_commands+=(flock)
if [[ "${0##*/}" == tinyshot-select ]]; then
  if [[ "$backend" == x11 ]]; then
    required_commands=(slop "${required_commands[@]}")
  elif [[ "$backend" == wayland ]]; then
    required_commands=(slurp "${required_commands[@]}")
  elif [[ "$backend" == kde-portal ]]; then
    required_commands=(slurp "${required_commands[@]}")
  fi
fi
missing_commands=()
for command in "${required_commands[@]}"; do
  if ! command -v "$command" >/dev/null 2>&1; then
    missing_commands+=("$command")
  fi
done
if ((${#missing_commands[@]} > 0)); then
  printf '%s: missing required command(s): %s\n' "${0##*/}" "${missing_commands[*]}" >&2
  printf 'Install the missing dependencies and try again.\n' >&2
  exit 127
fi

# Hold one lock across selection, capture, clipboard and geometry persistence.
# Keep the file: unlinking a locked inode would allow a second lock to coexist.
cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}"
mkdir -p "$cache_dir"
exec {tinyshot_lock_fd}>"$cache_dir/tinyshot.lock"
if ! flock -n "$tinyshot_lock_fd"; then
  printf '%s: another Tinyshot invocation is running.\n' "${0##*/}" >&2
  exit 1
fi

portal_helper="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/tinyshot-portal.py"
if [[ "$backend" == portal || "$backend" == kde-portal ]]; then
  python3 "$portal_helper" check
fi

cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}"
# Keep the original X11 cache path for existing selections.
geometry_file="$cache_dir/tinyshot-geometry"
if [[ "$backend" == wayland ]]; then
  geometry_file="$cache_dir/tinyshot-geometry-wayland"
elif [[ "$backend" == portal ]]; then
  geometry_file="$cache_dir/tinyshot-geometry-portal"
elif [[ "$backend" == kde-portal ]]; then
  geometry_file="$cache_dir/tinyshot-geometry-kde-portal"
fi
screenshot_dir="$HOME/Pictures/Screenshots"
screenshot_file="$screenshot_dir/$(date '+tinyshot-%Y%m%d-%H%M%S-%3N.png')"

# Clipboard tools may fork a serving process; do not let it retain our lock.
capture() {
  if [[ "$backend" == portal ]]; then
    python3 "$portal_helper" repeat --geometry "$geom" --output "$screenshot_file"
    wl-copy --type image/png <"$screenshot_file" {tinyshot_lock_fd}>&-
  elif [[ "$backend" == kde-portal ]]; then
    python3 "$portal_helper" kde-repeat --geometry "$geom" --output "$screenshot_file"
    wl-copy --type image/png <"$screenshot_file" {tinyshot_lock_fd}>&-
  elif [[ "$backend" == wayland ]]; then
    # grim omits the cursor by default, matching maim -u.
    if ! grim -g "$geom" - >"$screenshot_file"; then
      rm -f -- "$screenshot_file"
      printf '%s: Wayland capture failed. The compositor must support grim screenshot protocols.\n' "${0##*/}" >&2
      return 1
    fi
    wl-copy --type image/png <"$screenshot_file" {tinyshot_lock_fd}>&-
  else
    if ! maim -u -g "$geom" >"$screenshot_file"; then
      rm -f -- "$screenshot_file"
      return 1
    fi
    xclip -selection clipboard -t image/png <"$screenshot_file" {tinyshot_lock_fd}>&-
  fi
}
