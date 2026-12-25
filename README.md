# Squaredrop

Monosquare floating drag-and-drop staging shelf for Wayland (GTK4).

> [!CAUTION]
> **Vibecoded Project:** Squaredrop was vibecoded with Google Antigravity to burn free Christmas AI tokens and is shipped without manual code review.

## Features

- **Cross-workspace drag and drop:** pin the floating shelf in your compositor so you can collect files on one workspace and drop them on another.
- **Browser image & clipboard support:** drop files, folders, browser images (`image/*`, HTML `<img>`, `http(s)://`, `data:image/`), or clipboard contents directly onto the shelf.
- **Single-instance persistence:** hiding the window (`Esc` or `X`) keeps staged items alive in memory until you clear or quit (`Ctrl+Q`).
- **Two drop modes (`KEEP` / `AUTO`):** keep items after dragging out, or auto-remove and close once dropped (`k`).
- **Optional companion tools in `PATH`:** automatically enables video shrinking (`clip-shrink`), image annotation (`satty`), and QR/link sharing (`clip-qr`) when present.

## Basic Tutorial

1. **Open the shelf:** run `squaredrop --toggle` (or bind it to `SUPER + B` in your compositor).
2. **Stage items:**
   - Drag files from your file manager or drag images directly from your browser onto the window.
   - Or press `v` (or run `squaredrop --add-clipboard`) to pull files/images/text from the Wayland clipboard.
   - Or click the empty drop box / press `o` to browse with the file picker.
3. **Switch workspace:** focus your browser, chat app, or another folder while the pinned shelf stays on screen.
4. **Drop out:** drag an individual card (or the **`DRAG ALL (N)`** button at the bottom) straight into Discord, a web upload form, or a file manager.

## Shortcuts & Controls

### Inside the Window

| Key / Action | Effect |
| :--- | :--- |
| **Drag card** | Drag that single file/folder into any target window |
| **Drag `DRAG ALL (N)`** | Drag all staged items together |
| **Double-click card** | Open item with `xdg-open` |
| `v` | Stage current clipboard (`file://` URIs, image, or text) |
| `o` | Open file picker |
| `c` | Copy all staged `file://` URIs to clipboard |
| `q` | Share staged item(s) via `clip-qr` (if installed) |
| `k` | Toggle `KEEP` / `AUTO` mode |
| `Del` / `BackSpace` | Clear all staged items |
| `Esc` | Hide shelf (keeps items) or quit if empty |
| `Ctrl + Q` | Quit completely |

### CLI Flags

```bash
squaredrop --toggle         # Show, hide (keeping items), or quit if empty
squaredrop --add-clipboard  # Open shelf and stage current clipboard
squaredrop FILE...          # Open shelf and stage specific paths
squaredrop --version        # Print version
squaredrop --help           # Print usage
```

## Companion Tools & Config

Squaredrop checks `PATH` at runtime and shows extra buttons automatically if available:

- **`satty`** -> `[A]` button on image cards (annotate and replace staged image)
- **`clip-shrink`** -> `[S]` button on video cards (compress under 20 MiB and replace staged video)
- **`clip-qr`** -> `[Q]` header button (generate QR / upload link for staged file(s))

Optional overrides can be placed in `~/.config/squaredrop/config.json`:

```json
{
  "colors": {
    "accent": "#00feff"
  },
  "tools": {
    "annotate": "satty",
    "shrink": "clip-shrink",
    "share": "clip-qr"
  }
}
```

## Installation

### Nix / NixOS

```bash
nix run github:TXG0Fk3/Squaredrop
```

### Hyprland Example Config

```lua
hl.bind("SUPER + B",         hl.dsp.exec_cmd("squaredrop --toggle"))
hl.bind("SUPER + SHIFT + B", hl.dsp.exec_cmd("squaredrop --add-clipboard"))

hl.window_rule({
    name            = "squaredrop",
    match           = { class = "^dev\\.txg0fk3\\.Squaredrop$" },
    size            = { 380, 480 },
    move            = { "monitor_w-window_w-16", "monitor_h-window_h-16" },
    float           = true,
    pin             = true,
    no_screen_share = true,
    border_color    = "rgba(00feffff)",
})
```

### Distro Packages

Download `.pkg.tar.zst`, `.deb`, `.rpm`, `.tar.gz`, or the standalone script from [Releases](https://github.com/TXG0Fk3/Squaredrop/releases). Runtime dependencies: `python3`, `python-gobject` (`PyGObject`), `gtk4`, `wl-clipboard`, `xdg-utils` (optional: `ffmpegthumbnailer`, `libnotify` / `dunst`).

## License

[MIT](LICENSE)
