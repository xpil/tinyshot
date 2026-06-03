# tinyshot

Two small Bash scripts for saving rectangular screenshots and copying them to the clipboard.

## Dependencies

- `slop`
- `maim`
- `xclip`

## Usage

Select an area, save its geometry, save the screenshot, and copy it to the clipboard:

```bash
./tinyshot-select
```

Repeat the last selected area without selecting again, saving and copying a new screenshot:

```bash
./tinyshot-repeat
```

Each screenshot is saved to `$HOME/Pictures/Screenshots` with a filename like
`tinyshot-YYYYmmDD-HHMMSS-CCC.png`, where `CCC` is milliseconds.

The last geometry is stored at `${XDG_CACHE_HOME:-$HOME/.cache}/tinyshot-geometry`.
