#!/usr/bin/env python3
"""Squaredrop: Monosquare floating drag-and-drop staging shelf for Wayland (GTK4)."""

import base64
import binascii
import contextlib
import html
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

__version__ = "2026.1225.1"

APP_ID = "dev.txg0fk3.Squaredrop"

IMAGE_EXTS = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".avif", ".heic", ".jxl",
}
VIDEO_EXTS = {
    ".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".flv", ".wmv", ".ts",
}
ARCHIVE_EXTS = {
    ".zip", ".tar", ".gz", ".bz2", ".xz", ".zst", ".7z", ".rar",
}

DEFAULT_COLORS = {
    "bg": "#000000",
    "fg": "#ffffff",
    "dim": "#595959",
    "accent": "#00feff",
    "mid": "#999999",
    "layer1": "#1a1a1a",
    "layer2": "#262626",
    "red": "#ff4560",
    "green": "#39ff88",
    "yellow": "#ffe600",
}

DEFAULT_TOOLS = {
    "annotate": "satty",
    "shrink": "clip-shrink",
    "share": "clip-qr",
}


def load_user_config() -> dict:
    cfg_home = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
    cfg_path = os.path.join(cfg_home, "squaredrop", "config.json")
    try:
        with open(cfg_path, encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


_USER_CFG = load_user_config()
_CFG_COLORS = _USER_CFG.get("colors", {}) if isinstance(_USER_CFG.get("colors"), dict) else {}
_CFG_TOOLS = _USER_CFG.get("tools", {}) if isinstance(_USER_CFG.get("tools"), dict) else {}

COLORS = {
    k: os.environ.get(f"SQUAREDROP_{k.upper()}", _CFG_COLORS.get(k, v))
    for k, v in DEFAULT_COLORS.items()
}

TOOLS = {
    k: os.environ.get(f"SQUAREDROP_TOOL_{k.upper()}", _CFG_TOOLS.get(k, v))
    for k, v in DEFAULT_TOOLS.items()
}


def resolve_bin(var: str, fallback: str) -> str:
    return os.environ.get(var) or shutil.which(fallback) or fallback


WL_COPY = resolve_bin("SQUAREDROP_WL_COPY", "wl-copy")
WL_PASTE = resolve_bin("SQUAREDROP_WL_PASTE", "wl-paste")
XDG_OPEN = resolve_bin("SQUAREDROP_XDG_OPEN", "xdg-open")
FFMPEGTHUMBNAILER = resolve_bin("SQUAREDROP_FFMPEGTHUMBNAILER", "ffmpegthumbnailer")


def human_size(num_bytes: int) -> str:
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    val = float(num_bytes)
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(val)} B"
            return f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{num_bytes} B"


def path_kind(path: str) -> str:
    if os.path.isdir(path):
        return "dir"
    ext = Path(path).suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in ARCHIVE_EXTS:
        return "archive"
    mime, _ = mimetypes.guess_type(path)
    if mime:
        if mime.startswith("image/"):
            return "image"
        if mime.startswith("video/"):
            return "video"
    return "file"


def kind_glyph(kind: str) -> str:
    return {
        "dir": "󰉋",
        "image": "󰋩",
        "video": "󰕧",
        "archive": "󰗄",
        "file": "󰈔",
    }.get(kind, "󰈔")


def file_uri(path: str) -> str:
    return "file://" + quote(os.path.abspath(path), safe="/")


def extract_html_img_src(html_text: str) -> str | None:
    m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', html_text, re.IGNORECASE)
    if not m:
        return None
    return html.unescape(m.group(1)).strip() or None


def decode_moz_url(raw_bytes: bytes) -> str:
    text = raw_bytes.decode("utf-16-le", errors="ignore").replace("\x00", "")
    lines = text.splitlines()
    return lines[0].strip() if lines else ""


def decode_data_image_uri(uri: str) -> tuple[str, bytes] | None:
    if not uri.startswith("data:image/") or ";base64," not in uri:
        return None
    try:
        header, b64 = uri.split(";base64,", 1)
        ext = header.split("/", 1)[1].split("+", 1)[0].lower() or "png"
        if ext == "jpeg":
            ext = "jpg"
        return ext, base64.b64decode(b64)
    except (ValueError, binascii.Error):
        return None


def parse_local_refs(raw: str) -> list[str]:
    paths: list[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("file://"):
            candidate = unquote(urlparse(line).path)
        elif line.startswith("/"):
            candidate = line
        else:
            continue
        if os.path.exists(candidate):
            paths.append(candidate)
    return paths


def cleanup_stale_files(directory: str, max_age_sec: float = 3600.0) -> int:
    removed = 0
    cutoff = time.time() - max_age_sec
    try:
        entries = list(os.scandir(directory))
    except OSError:
        return 0
    for entry in entries:
        try:
            if entry.is_file(follow_symlinks=False) and entry.stat(follow_symlinks=False).st_mtime < cutoff:
                os.remove(entry.path)
                removed += 1
        except OSError:
            pass
    return removed


def notify(summary: str, body: str, urgency: str = "low", timeout_ms: int = 2500) -> None:
    dunstify = shutil.which("dunstify")
    if dunstify:
        cmd = [dunstify, "-a", "squaredrop", "-u", urgency, "-t", str(timeout_ms), summary, body]
    else:
        notify_send = shutil.which("notify-send")
        if not notify_send:
            return
        cmd = [notify_send, "-a", "squaredrop", "-u", urgency, "-t", str(timeout_ms), summary, body]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def copy_uris_to_clipboard(paths: list[str]) -> bool:
    if not paths:
        return False
    payload = ("\r\n".join(file_uri(p) for p in paths) + "\r\n").encode("utf-8")
    try:
        proc = subprocess.Popen(
            [WL_COPY, "--type", "text/uri-list"],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        assert proc.stdin is not None
        proc.stdin.write(payload)
        proc.stdin.close()
        return True
    except OSError:
        return False


def build_css() -> str:
    c = COLORS
    return f"""
    * {{
      border-radius: 0;
      box-shadow: none;
      text-shadow: none;
      font-family: "JetBrainsMono Nerd Font", "JetBrains Mono", monospace;
      font-variant-numeric: tabular-nums;
      transition: none;
    }}

    window.shelf-window {{
      background-color: {c["bg"]};
      color: {c["fg"]};
    }}

    .shelf-root {{
      background-color: {c["bg"]};
    }}

    .shelf-header {{
      background-color: {c["bg"]};
      border-bottom: 1px solid {c["fg"]};
      padding: 8px 10px;
    }}

    .shelf-title-badge {{
      background-color: {c["fg"]};
      color: {c["bg"]};
      font-size: 12px;
      font-weight: 700;
      padding: 3px 8px;
    }}

    .shelf-count-badge {{
      background-color: {c["bg"]};
      color: {c["dim"]};
      border: 1px solid {c["dim"]};
      font-size: 11px;
      font-weight: 700;
      padding: 2px 6px;
    }}
    .shelf-count-badge.has-items {{
      color: {c["accent"]};
      border-color: {c["accent"]};
    }}

    button.ms-btn {{
      background-color: {c["bg"]};
      background-image: none;
      color: {c["fg"]};
      border: 1px solid {c["fg"]};
      font-size: 11px;
      font-weight: 700;
      padding: 3px 8px;
      min-height: 22px;
      min-width: 24px;
    }}
    button.ms-btn label {{
      color: {c["fg"]};
    }}

    button.ms-btn-keep {{
      border-color: {c["accent"]};
      color: {c["accent"]};
    }}
    button.ms-btn-keep label {{
      color: {c["accent"]};
    }}

    button.ms-btn-primary {{
      background-color: {c["accent"]};
      color: {c["bg"]};
      border: 1px solid {c["accent"]};
      font-size: 12px;
      font-weight: 700;
      padding: 6px 10px;
      min-height: 30px;
    }}
    button.ms-btn-primary label {{
      color: {c["bg"]};
    }}

    button.ms-btn-danger {{
      background-color: {c["bg"]};
      color: {c["red"]};
      border: 1px solid {c["red"]};
      font-size: 11px;
      font-weight: 700;
      padding: 3px 8px;
      min-height: 22px;
      min-width: 24px;
    }}
    button.ms-btn-danger label {{
      color: {c["red"]};
    }}

    button.ms-btn:hover,
    button.ms-btn:active,
    button.ms-btn-keep:hover,
    button.ms-btn-keep:active,
    button.ms-btn-primary:hover,
    button.ms-btn-primary:active {{
      background-color: {c["fg"]};
      color: {c["bg"]};
      border-color: {c["fg"]};
    }}
    button.ms-btn:hover label,
    button.ms-btn:active label,
    button.ms-btn-keep:hover label,
    button.ms-btn-keep:active label,
    button.ms-btn-primary:hover label,
    button.ms-btn-primary:active label {{
      color: {c["bg"]};
    }}

    button.ms-btn-danger:hover,
    button.ms-btn-danger:active {{
      background-color: {c["red"]};
      color: {c["bg"]};
      border-color: {c["red"]};
    }}
    button.ms-btn-danger:hover label,
    button.ms-btn-danger:active label {{
      color: {c["bg"]};
    }}

    /* Disabled rules must stay last so hover never overrides them */
    button.ms-btn:disabled,
    button.ms-btn-primary:disabled,
    button.ms-btn-danger:disabled {{
      background-color: {c["bg"]};
      color: {c["dim"]};
      border-color: {c["dim"]};
    }}
    button.ms-btn:disabled label,
    button.ms-btn-primary:disabled label,
    button.ms-btn-danger:disabled label {{
      color: {c["dim"]};
    }}

    .shelf-drop-zone {{
      background-color: {c["bg"]};
      border: 1px solid {c["dim"]};
      margin: 12px;
      padding: 20px;
    }}
    .shelf-drop-zone:hover,
    .shelf-root.drop-active .shelf-drop-zone {{
      border-color: {c["accent"]};
    }}

    .shelf-drop-title {{
      color: {c["fg"]};
      font-size: 13px;
      font-weight: 700;
    }}
    .shelf-root.drop-active .shelf-drop-title {{
      color: {c["accent"]};
    }}

    .shelf-drop-sub {{
      color: {c["dim"]};
      font-size: 11px;
    }}
    .shelf-hint-key {{
      color: {c["accent"]};
      font-size: 11px;
      font-weight: 700;
    }}
    .shelf-hint-verb {{
      color: {c["fg"]};
      font-size: 11px;
    }}

    .shelf-scroll {{
      background-color: {c["bg"]};
    }}
    .shelf-scroll.drop-active {{
      background-color: {c["layer1"]};
    }}

    scrollbar {{
      background-color: {c["bg"]};
      border: none;
    }}
    scrollbar slider {{
      background-color: {c["fg"]};
      min-width: 4px;
      min-height: 24px;
    }}
    scrollbar slider:hover {{
      background-color: {c["accent"]};
    }}

    .shelf-list {{
      background-color: transparent;
      padding: 10px;
    }}

    .shelf-card {{
      background-color: {c["bg"]};
      border: 1px solid {c["fg"]};
      padding: 6px 8px;
    }}
    .shelf-card:hover {{
      border-color: {c["accent"]};
    }}
    .shelf-card.busy {{
      border-color: {c["accent"]};
    }}

    .shelf-thumb-box {{
      background-color: {c["bg"]};
      border: 1px solid {c["dim"]};
      min-width: 40px;
      min-height: 40px;
    }}
    .shelf-thumb-glyph {{
      color: {c["fg"]};
      font-size: 18px;
    }}
    .shelf-card-name {{
      color: {c["fg"]};
      font-size: 12px;
      font-weight: 700;
    }}
    .shelf-card-meta {{
      color: {c["dim"]};
      font-size: 10px;
    }}
    .shelf-card.busy .shelf-card-meta {{
      color: {c["accent"]};
    }}

    .shelf-footer {{
      background-color: {c["bg"]};
      border-top: 1px solid {c["fg"]};
      padding: 8px 10px;
    }}
    """


def run_gui(argv: list[str]) -> int:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    gi.require_version("GdkPixbuf", "2.0")

    from gi.repository import Gdk, GdkPixbuf, Gio, GLib, GObject, Gtk, Pango

    def build_file_content_provider(paths: list[str]) -> Gdk.ContentProvider:
        gio_files = [Gio.File.new_for_path(p) for p in paths]
        file_list = Gdk.FileList.new_from_list(gio_files)
        val = GObject.Value(Gdk.FileList, file_list)
        p_filelist = Gdk.ContentProvider.new_for_value(val)

        uri_payload = ("\r\n".join(file_uri(p) for p in paths) + "\r\n").encode("utf-8")
        p_urilist = Gdk.ContentProvider.new_for_bytes("text/uri-list", GLib.Bytes.new(uri_payload))
        return Gdk.ContentProvider.new_union([p_filelist, p_urilist])

    class StagedItem:
        def __init__(self, path: str) -> None:
            self.path = os.path.abspath(path)
            self.real = os.path.realpath(self.path)
            self.kind = path_kind(self.path)
            self.busy_text: str | None = None
            self.thumb_texture: Gdk.Texture | None = None
            self.thumb_loaded = False

    class SquaredropApp(Gtk.Application):
        def __init__(self) -> None:
            super().__init__(
                application_id=APP_ID,
                flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
            )
            self.win: Gtk.ApplicationWindow | None = None
            self.items: list[StagedItem] = []
            self.temp_files: set[str] = set()
            self.keep_mode = True
            self._held = False
            self._quit_timer_id: int | None = None
            self._runtime_dir = os.path.join(
                os.environ.get("XDG_RUNTIME_DIR", "/tmp"),
                "squaredrop",
            )
            os.makedirs(self._runtime_dir, exist_ok=True)
            cleanup_stale_files(self._runtime_dir)

        def _set_held(self, want_hold: bool) -> None:
            if want_hold and not self._held:
                self.hold()
                self._held = True
            elif not want_hold and self._held:
                self.release()
                self._held = False

        def _schedule_delayed_quit(self, delay_ms: int = 300) -> None:
            if self._quit_timer_id is not None:
                GLib.source_remove(self._quit_timer_id)
                self._quit_timer_id = None
            if self.win is not None:
                self.win.set_visible(False)
            self._set_held(True)

            def _do_quit() -> bool:
                self._quit_timer_id = None
                self._set_held(False)
                self.quit()
                return False

            self._quit_timer_id = GLib.timeout_add(delay_ms, _do_quit)

        def do_startup(self) -> None:
            Gtk.Application.do_startup(self)
            provider = Gtk.CssProvider()
            provider.load_from_data(build_css().encode("utf-8"))
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display,
                    provider,
                    Gtk.STYLE_PROVIDER_PRIORITY_USER + 10,
                )

        def do_activate(self) -> None:
            if self._quit_timer_id is not None:
                GLib.source_remove(self._quit_timer_id)
                self._quit_timer_id = None
            self._ensure_window()
            assert self.win is not None
            self._set_held(False)
            self.win.set_visible(True)
            self.win.present()

        def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
            args = command_line.get_arguments()[1:]
            if not args or args == ["--toggle"]:
                if self.win is not None and self.win.is_visible():
                    self._hide_or_quit()
                else:
                    self.activate()
                return 0

            self.activate()
            if "--add-clipboard" in args:
                self.stage_from_clipboard()
            for arg in args:
                if not arg.startswith("-"):
                    self.stage_paths([arg])
            return 0

        def _ensure_window(self) -> None:
            if self.win is not None:
                return

            win = Gtk.ApplicationWindow(application=self, title="Squaredrop")
            win.set_default_size(380, 480)
            win.set_decorated(False)
            win.add_css_class("shelf-window")
            win.connect("close-request", self._on_close_request)
            self.win = win

            root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            root.add_css_class("shelf-root")
            self.root_box = root

            drop_formats = Gdk.ContentFormats.new([
                "image/png",
                "image/jpeg",
                "image/webp",
                "image/gif",
                "image/bmp",
                "image/svg+xml",
                "text/uri-list",
                "text/html",
                "text/x-moz-url",
                "text/plain;charset=utf-8",
                "text/plain",
            ])
            drop_target = Gtk.DropTargetAsync.new(
                drop_formats,
                Gdk.DragAction.COPY | Gdk.DragAction.MOVE,
            )
            drop_target.connect("drag-enter", self._on_drop_enter)
            drop_target.connect("drag-leave", self._on_drop_leave)
            drop_target.connect("drop", self._on_drop)
            root.add_controller(drop_target)

            key_ctrl = Gtk.EventControllerKey()
            key_ctrl.connect("key-pressed", self._on_key_pressed)
            win.add_controller(key_ctrl)

            handle = Gtk.WindowHandle()
            header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            header.add_css_class("shelf-header")

            title_lbl = Gtk.Label(label="SQUAREDROP")
            title_lbl.add_css_class("shelf-title-badge")
            header.append(title_lbl)

            self.count_lbl = Gtk.Label(label="[0]")
            self.count_lbl.add_css_class("shelf-count-badge")
            header.append(self.count_lbl)

            spacer = Gtk.Box()
            spacer.set_hexpand(True)
            header.append(spacer)

            self.keep_btn = Gtk.Button(label="KEEP")
            self.keep_btn.add_css_class("ms-btn")
            self.keep_btn.add_css_class("ms-btn-keep")
            self.keep_btn.set_tooltip_text("Toggle KEEP / AUTO clear after drag [k]")
            self.keep_btn.connect("clicked", lambda *_: self.toggle_keep_mode())
            header.append(self.keep_btn)

            paste_btn = Gtk.Button(label="+")
            paste_btn.add_css_class("ms-btn")
            paste_btn.set_tooltip_text("Stage from clipboard [v]")
            paste_btn.connect("clicked", lambda *_: self.stage_from_clipboard())
            header.append(paste_btn)

            self.copy_btn = Gtk.Button(label="C")
            self.copy_btn.add_css_class("ms-btn")
            self.copy_btn.set_tooltip_text("Copy all file URIs [c]")
            self.copy_btn.connect("clicked", lambda *_: self.copy_all_uris())
            header.append(self.copy_btn)

            self.qr_btn = Gtk.Button(label="Q")
            self.qr_btn.add_css_class("ms-btn")
            self.qr_btn.set_tooltip_text(f"Share via {TOOLS['share']} [q]")
            self.qr_btn.connect("clicked", lambda *_: self.share_via_tool())
            if shutil.which(TOOLS["share"]):
                header.append(self.qr_btn)

            close_btn = Gtk.Button(label="X")
            close_btn.add_css_class("ms-btn")
            close_btn.add_css_class("ms-btn-danger")
            close_btn.set_tooltip_text("Hide shelf (keeps items) / Quit if empty [Esc]")
            close_btn.connect("clicked", lambda *_: self._hide_or_quit())
            header.append(close_btn)

            handle.set_child(header)
            root.append(handle)

            self.stack = Gtk.Stack()
            self.stack.set_vexpand(True)
            self.stack.set_transition_type(Gtk.StackTransitionType.NONE)

            empty_zone = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            empty_zone.add_css_class("shelf-drop-zone")
            empty_zone.set_valign(Gtk.Align.FILL)
            empty_zone.set_halign(Gtk.Align.FILL)

            empty_center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            empty_center.set_valign(Gtk.Align.CENTER)
            empty_center.set_vexpand(True)

            self.empty_title = Gtk.Label(label="DROP FILES HERE")
            self.empty_title.add_css_class("shelf-drop-title")
            empty_center.append(self.empty_title)

            empty_sub = Gtk.Label(label="Click to browse or drag across workspaces")
            empty_sub.add_css_class("shelf-drop-sub")
            empty_center.append(empty_sub)

            hints = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            hints.set_halign(Gtk.Align.CENTER)
            for key_txt, verb_txt in (("[v]", "paste"), ("[o]", "open"), ("[Esc]", "close")):
                k = Gtk.Label(label=key_txt)
                k.add_css_class("shelf-hint-key")
                v = Gtk.Label(label=verb_txt)
                v.add_css_class("shelf-hint-verb")
                hints.append(k)
                hints.append(v)
            empty_center.append(hints)
            empty_zone.append(empty_center)

            empty_click = Gtk.GestureClick()
            empty_click.connect("released", lambda *_: self.open_file_picker())
            empty_zone.add_controller(empty_click)

            self.stack.add_named(empty_zone, "empty")

            self.scroll = Gtk.ScrolledWindow()
            self.scroll.add_css_class("shelf-scroll")
            self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            self.scroll.set_vexpand(True)

            self.list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            self.list_box.add_css_class("shelf-list")
            self.list_box.set_valign(Gtk.Align.START)
            self.scroll.set_child(self.list_box)
            self.stack.add_named(self.scroll, "list")

            root.append(self.stack)

            footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            footer.add_css_class("shelf-footer")

            self.drag_all_btn = Gtk.Button(label="DRAG ALL (0)")
            self.drag_all_btn.add_css_class("ms-btn-primary")
            self.drag_all_btn.set_hexpand(True)
            self.drag_all_btn.set_tooltip_text("Drag all staged files to any window")

            all_drag = Gtk.DragSource()
            all_drag.set_actions(Gdk.DragAction.COPY)
            all_drag_state = {"cancelled": False}
            all_drag.connect("prepare", self._on_drag_all_prepare)
            all_drag.connect("drag-begin", lambda *_: all_drag_state.__setitem__("cancelled", False))
            all_drag.connect("drag-cancel", lambda *_: (all_drag_state.__setitem__("cancelled", True), False)[1])
            all_drag.connect("drag-end", lambda *_: self._on_drag_all_end(all_drag_state["cancelled"]))
            self.drag_all_btn.add_controller(all_drag)
            footer.append(self.drag_all_btn)

            self.clear_btn = Gtk.Button(label="CLEAR")
            self.clear_btn.add_css_class("ms-btn-danger")
            self.clear_btn.set_tooltip_text("Clear staged items [Del]")
            self.clear_btn.connect("clicked", lambda *_: self.clear_items())
            footer.append(self.clear_btn)

            root.append(footer)
            win.set_child(root)
            self._refresh_ui()

        def _on_close_request(self, *_args) -> bool:
            self._hide_or_quit()
            return True

        def _hide_or_quit(self) -> None:
            if not self.items:
                self._set_held(False)
                self.quit()
            elif self.win is not None:
                self._set_held(True)
                self.win.set_visible(False)

        def _on_key_pressed(self, _ctrl, keyval: int, _keycode: int, state: Gdk.ModifierType) -> bool:
            ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
            name = Gdk.keyval_name(keyval) or ""
            lower = name.lower()

            if ctrl and lower == "q":
                self._set_held(False)
                self.quit()
                return True
            if lower == "escape":
                self._hide_or_quit()
                return True
            if lower == "v":
                self.stage_from_clipboard()
                return True
            if lower == "o":
                self.open_file_picker()
                return True
            if lower == "c":
                self.copy_all_uris()
                return True
            if lower == "q" and not ctrl:
                self.share_via_tool()
                return True
            if lower == "k":
                self.toggle_keep_mode()
                return True
            if lower in ("delete", "backspace"):
                self.clear_items()
                return True
            return False

        def toggle_keep_mode(self) -> None:
            self.keep_mode = not self.keep_mode
            if self.keep_mode:
                self.keep_btn.set_label("KEEP")
                self.keep_btn.add_css_class("ms-btn-keep")
            else:
                self.keep_btn.set_label("AUTO")
                self.keep_btn.remove_css_class("ms-btn-keep")

        def open_file_picker(self) -> None:
            if self.win is None:
                return
            dialog = Gtk.FileDialog()
            dialog.set_title("Stage Files")
            dialog.open_multiple(self.win, None, self._on_files_picked)

        def _on_files_picked(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
            try:
                files = dialog.open_multiple_finish(result)
            except GLib.Error:
                return
            paths = []
            for i in range(files.get_n_items()):
                f = files.get_item(i)
                if isinstance(f, Gio.File) and f.get_path():
                    paths.append(f.get_path())
            self.stage_paths(paths)

        def _on_drop_enter(self, _target, _drop, _x: float, _y: float) -> Gdk.DragAction:
            self.root_box.add_css_class("drop-active")
            self.scroll.add_css_class("drop-active")
            self.empty_title.set_label("DROP TO STAGE")
            return Gdk.DragAction.COPY

        def _on_drop_leave(self, _target, _drop) -> None:
            self.root_box.remove_css_class("drop-active")
            self.scroll.remove_css_class("drop-active")
            self.empty_title.set_label("DROP FILES HERE")

        def _on_drop(self, _target, drop: Gdk.Drop, _x: float, _y: float) -> bool:
            self.root_box.remove_css_class("drop-active")
            self.scroll.remove_css_class("drop-active")
            self.empty_title.set_label("DROP FILES HERE")

            offered = drop.get_formats().get_mime_types()
            drop.read_async(offered, GLib.PRIORITY_DEFAULT, None, self._on_drop_read)
            return True

        def _on_drop_read(self, drop: Gdk.Drop, result: Gio.AsyncResult) -> None:
            try:
                stream, mime = drop.read_finish(result)
            except GLib.Error:
                drop.finish(Gdk.DragAction(0))
                return

            def worker() -> None:
                chunks: list[bytes] = []
                try:
                    while True:
                        chunk = stream.read_bytes(65536, None)
                        data_bytes = chunk.get_data()
                        if not data_bytes:
                            break
                        chunks.append(data_bytes)
                except (GLib.Error, OSError):
                    chunks.clear()
                finally:
                    with contextlib.suppress(GLib.Error, OSError):
                        stream.close(None)

                raw_bytes = b"".join(chunks)
                staged_paths, temp_created, err_msg = self._process_drop_payload(mime, raw_bytes)

                def finish() -> bool:
                    for tp in temp_created:
                        self.temp_files.add(tp)
                    added = self.stage_paths(staged_paths) if staged_paths else 0
                    if err_msg and added == 0:
                        notify("SQUAREDROP", err_msg, urgency="normal")
                    drop.finish(Gdk.DragAction.COPY if added > 0 else Gdk.DragAction(0))
                    return False

                GLib.idle_add(finish)

            threading.Thread(target=worker, daemon=True).start()

        def _process_drop_payload(self, mime: str, raw_bytes: bytes) -> tuple[list[str], list[str], str | None]:
            if not raw_bytes:
                return [], [], None

            mime_base = mime.split(";", 1)[0].strip().lower()
            if mime_base.startswith("image/"):
                ext = mime_base.split("/", 1)[1]
                if ext == "jpeg":
                    ext = "jpg"
                elif ext == "svg+xml":
                    ext = "svg"
                out = os.path.join(self._runtime_dir, f"drop-{int(time.time() * 1000)}.{ext or 'png'}")
                with open(out, "wb") as fh:
                    fh.write(raw_bytes)
                return [out], [out], None

            if mime_base == "text/x-moz-url":
                return self._resolve_dropped_ref(decode_moz_url(raw_bytes))

            text = raw_bytes.decode("utf-8", errors="replace")

            if mime_base == "text/html":
                src_url = extract_html_img_src(text)
                return self._resolve_dropped_ref(src_url) if src_url else ([], [], None)

            if mime_base == "text/uri-list":
                staged: list[str] = []
                temps: list[str] = []
                last_err: str | None = None
                for line in text.splitlines():
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    p_list, t_list, err = self._resolve_dropped_ref(line)
                    staged.extend(p_list)
                    temps.extend(t_list)
                    if err:
                        last_err = err
                return staged, temps, last_err

            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            if lines and all(ln.startswith(("/", "file://", "http://", "https://", "data:image/")) for ln in lines):
                staged = []
                temps = []
                last_err = None
                for ln in lines:
                    p_list, t_list, err = self._resolve_dropped_ref(ln)
                    staged.extend(p_list)
                    temps.extend(t_list)
                    if err:
                        last_err = err
                return staged, temps, last_err

            if text.strip():
                out = os.path.join(self._runtime_dir, f"snippet-{int(time.time() * 1000)}.txt")
                with open(out, "w", encoding="utf-8") as fh:
                    fh.write(text)
                return [out], [out], None
            return [], [], None

        def _resolve_dropped_ref(self, ref: str) -> tuple[list[str], list[str], str | None]:
            if not ref:
                return [], [], None
            if ref.startswith("file://"):
                candidate = unquote(urlparse(ref).path)
                return ([candidate], [], None) if os.path.exists(candidate) else ([], [], None)
            if ref.startswith("/"):
                return ([ref], [], None) if os.path.exists(ref) else ([], [], None)
            decoded = decode_data_image_uri(ref)
            if decoded is not None:
                ext, raw = decoded
                out = os.path.join(self._runtime_dir, f"drop-{int(time.time() * 1000)}.{ext}")
                with open(out, "wb") as fh:
                    fh.write(raw)
                return [out], [out], None
            if ref.startswith(("http://", "https://")):
                try:
                    req = urllib.request.Request(ref, headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        data = resp.read()
                        ctype = (resp.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                    if not data:
                        return [], [], "Empty download"
                    url_name = os.path.basename(unquote(urlparse(ref).path))
                    ext = Path(url_name).suffix
                    if not ext and ctype:
                        ext = mimetypes.guess_extension(ctype) or ""
                        if ext == ".jpe":
                            ext = ".jpg"
                    stem = Path(url_name).stem if url_name else f"drop-{int(time.time() * 1000)}"
                    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem)[:48] or "drop"
                    out = os.path.join(self._runtime_dir, f"{safe_stem}-{int(time.time() * 1000)}{ext or '.bin'}")
                    with open(out, "wb") as fh:
                        fh.write(data)
                    return [out], [out], None
                except (urllib.error.URLError, OSError, ValueError) as exc:
                    return [], [], f"Download failed: {exc}"
            return [], [], None

        def stage_from_clipboard(self) -> None:
            try:
                types_out = subprocess.check_output([WL_PASTE, "--list-types"], text=True, stderr=subprocess.DEVNULL)
            except (OSError, subprocess.CalledProcessError):
                notify("SQUAREDROP", "Clipboard is empty")
                return

            mime_types = [t.strip() for t in types_out.splitlines() if t.strip()]

            if "text/uri-list" in mime_types:
                try:
                    raw = subprocess.check_output(
                        [WL_PASTE, "--type", "text/uri-list"],
                        text=True,
                        stderr=subprocess.DEVNULL,
                    )
                    paths = parse_local_refs(raw)
                    if paths:
                        self.stage_paths(paths)
                        return
                except (OSError, subprocess.CalledProcessError):
                    pass

            img_mime = next((m for m in mime_types if m == "image/png"), None) or next(
                (m for m in mime_types if m.startswith("image/")),
                None,
            )
            if img_mime:
                ext = img_mime.split("/", 1)[1].split(";", 1)[0]
                if ext == "jpeg":
                    ext = "jpg"
                out = os.path.join(self._runtime_dir, f"clip-{int(time.time() * 1000)}.{ext or 'png'}")
                try:
                    data = subprocess.check_output(
                        [WL_PASTE, "--type", img_mime],
                        stderr=subprocess.DEVNULL,
                    )
                    if data:
                        with open(out, "wb") as fh:
                            fh.write(data)
                        self.temp_files.add(out)
                        self.stage_paths([out])
                        return
                except (OSError, subprocess.CalledProcessError):
                    pass

            if any(m.startswith("text/") or m in ("UTF8_STRING", "STRING") for m in mime_types):
                try:
                    text = subprocess.check_output(
                        [WL_PASTE, "--no-newline"],
                        text=True,
                        stderr=subprocess.DEVNULL,
                    )
                    paths = parse_local_refs(text)
                    if paths:
                        self.stage_paths(paths)
                        return
                    if text.strip():
                        out = os.path.join(self._runtime_dir, f"clip-{int(time.time() * 1000)}.txt")
                        with open(out, "w", encoding="utf-8") as fh:
                            fh.write(text)
                        self.temp_files.add(out)
                        self.stage_paths([out])
                        return
                except (OSError, subprocess.CalledProcessError):
                    pass

            notify("SQUAREDROP", "Clipboard is empty or unsupported")

        def stage_paths(self, paths: list[str]) -> int:
            existing_reals = {it.real for it in self.items}
            added = 0
            for p in paths:
                if not p or not os.path.exists(p):
                    continue
                real = os.path.realpath(p)
                if real in existing_reals:
                    continue
                existing_reals.add(real)
                item = StagedItem(p)
                self.items.append(item)
                added += 1
                self._load_thumb_async(item)
            if added:
                self._refresh_ui()
            return added

        def remove_item(
            self,
            item: StagedItem,
            close_if_empty: bool = False,
            delete_temp: bool = True,
        ) -> None:
            if item in self.items:
                self.items.remove(item)
            if item.path in self.temp_files:
                self.temp_files.discard(item.path)
                if delete_temp:
                    with contextlib.suppress(OSError):
                        if os.path.isfile(item.path):
                            os.remove(item.path)
            if close_if_empty and not self.items:
                self._schedule_delayed_quit()
                return
            self._refresh_ui()

        def clear_items(self, delete_temp: bool = True) -> None:
            for item in list(self.items):
                if item.path in self.temp_files:
                    self.temp_files.discard(item.path)
                    if delete_temp:
                        with contextlib.suppress(OSError):
                            if os.path.isfile(item.path):
                                os.remove(item.path)
            self.items.clear()
            self._refresh_ui()

        def copy_all_uris(self) -> None:
            paths = [it.path for it in self.items]
            if copy_uris_to_clipboard(paths):
                notify("SQUAREDROP", f"Copied {len(paths)} item(s) to clipboard")

        def share_via_tool(self) -> None:
            if not self.items:
                return
            share_bin = shutil.which(TOOLS["share"])
            if not share_bin:
                notify("SQUAREDROP", f"{TOOLS['share']} not found in PATH", urgency="normal")
                return
            paths = [it.path for it in self.items]
            if len(paths) == 1:
                cmd = [share_bin, paths[0]]
            else:
                copy_uris_to_clipboard(paths)
                cmd = [share_bin]
            try:
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            except OSError:
                notify("SQUAREDROP", f"Failed to launch {TOOLS['share']}", urgency="normal")

        def _load_thumb_async(self, item: StagedItem) -> None:
            if item.kind not in ("image", "video"):
                item.thumb_loaded = True
                return

            def worker() -> None:
                tex: Gdk.Texture | None = None
                tmp_thumb = ""
                try:
                    if item.kind == "image":
                        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(item.path, 40, 40, True)
                        tex = Gdk.Texture.new_for_pixbuf(pb)
                    elif item.kind == "video" and shutil.which(FFMPEGTHUMBNAILER):
                        tmp_thumb = os.path.join(self._runtime_dir, f"thumb-{id(item)}.png")
                        subprocess.run(
                            [FFMPEGTHUMBNAILER, "-i", item.path, "-o", tmp_thumb, "-s", "80", "-q", "5"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            timeout=5,
                            check=False,
                        )
                        if os.path.isfile(tmp_thumb) and os.path.getsize(tmp_thumb) > 0:
                            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(tmp_thumb, 40, 40, True)
                            tex = Gdk.Texture.new_for_pixbuf(pb)
                except (GLib.Error, OSError, subprocess.SubprocessError):
                    tex = None
                finally:
                    if tmp_thumb and os.path.isfile(tmp_thumb):
                        try:
                            os.remove(tmp_thumb)
                        except OSError:
                            pass

                def finish() -> bool:
                    item.thumb_texture = tex
                    item.thumb_loaded = True
                    self._refresh_ui()
                    return False

                GLib.idle_add(finish)

            threading.Thread(target=worker, daemon=True).start()

        def _shrink_video(self, item: StagedItem) -> None:
            if item.busy_text:
                return
            shrink_bin = shutil.which(TOOLS["shrink"])
            if not shrink_bin:
                notify("SQUAREDROP", f"{TOOLS['shrink']} not found in PATH", urgency="normal")
                return
            item.busy_text = "SHRINKING..."
            self._refresh_ui()

            stem = Path(item.path).stem
            cache_root = os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache"))
            expected = os.path.join(cache_root, "clip-shrink", f"{stem}-20mb.mp4")

            def worker() -> None:
                result_path: str | None = None
                try:
                    res = subprocess.run([shrink_bin, item.path], check=False)
                    if res.returncode == 0:
                        if os.path.isfile(expected) and os.path.getsize(expected) > 0:
                            result_path = expected
                        else:
                            try:
                                clip_raw = subprocess.check_output(
                                    [WL_PASTE, "--type", "text/uri-list"],
                                    text=True,
                                    stderr=subprocess.DEVNULL,
                                )
                                candidates = parse_local_refs(clip_raw)
                                if candidates and os.path.realpath(candidates[0]) != item.real:
                                    result_path = candidates[0]
                            except (OSError, subprocess.CalledProcessError):
                                pass
                except OSError:
                    result_path = None

                def finish() -> bool:
                    item.busy_text = None
                    if result_path:
                        item.path = os.path.abspath(result_path)
                        item.real = os.path.realpath(item.path)
                        item.kind = path_kind(item.path)
                        item.thumb_texture = None
                        item.thumb_loaded = False
                        self._load_thumb_async(item)
                    self._refresh_ui()
                    return False

                GLib.idle_add(finish)

            threading.Thread(target=worker, daemon=True).start()

        def _annotate_image(self, item: StagedItem) -> None:
            if item.busy_text:
                return
            annotate_bin = shutil.which(TOOLS["annotate"])
            if not annotate_bin:
                notify("SQUAREDROP", f"{TOOLS['annotate']} not found in PATH", urgency="normal")
                return
            out = os.path.join(self._runtime_dir, f"satty-{int(time.time() * 1000)}.png")
            item.busy_text = "ANNOTATING..."
            self._refresh_ui()

            def worker() -> None:
                ok = False
                try:
                    res = subprocess.run(
                        [annotate_bin, "--filename", item.path, "--output-filename", out],
                        check=False,
                    )
                    ok = res.returncode == 0 and os.path.isfile(out) and os.path.getsize(out) > 0
                except OSError:
                    ok = False

                def finish() -> bool:
                    item.busy_text = None
                    if ok:
                        if item.path in self.temp_files and os.path.isfile(item.path):
                            try:
                                os.remove(item.path)
                            except OSError:
                                pass
                            self.temp_files.discard(item.path)
                        self.temp_files.add(out)
                        item.path = os.path.abspath(out)
                        item.real = os.path.realpath(item.path)
                        item.kind = "image"
                        item.thumb_texture = None
                        item.thumb_loaded = False
                        self._load_thumb_async(item)
                    self._refresh_ui()
                    return False

                GLib.idle_add(finish)

            threading.Thread(target=worker, daemon=True).start()

        def _open_item(self, item: StagedItem) -> None:
            try:
                subprocess.Popen([XDG_OPEN, item.path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass

        def _on_drag_all_prepare(self, _source: Gtk.DragSource, _x: float, _y: float):
            if not self.items:
                return None
            return build_file_content_provider([it.path for it in self.items])

        def _on_drag_all_end(self, cancelled: bool) -> None:
            if not cancelled and not self.keep_mode:
                self.clear_items(delete_temp=False)
                self._schedule_delayed_quit()

        def _refresh_ui(self) -> None:
            count = len(self.items)
            self.count_lbl.set_label(f"[{count}]")
            if count > 0:
                self.count_lbl.add_css_class("has-items")
            else:
                self.count_lbl.remove_css_class("has-items")

            self.drag_all_btn.set_label(f"DRAG ALL ({count})")
            self.drag_all_btn.set_sensitive(count > 0)
            self.clear_btn.set_sensitive(count > 0)
            self.copy_btn.set_sensitive(count > 0)
            self.qr_btn.set_sensitive(count > 0)

            child = self.list_box.get_first_child()
            while child is not None:
                nxt = child.get_next_sibling()
                self.list_box.remove(child)
                child = nxt

            if count == 0:
                self.stack.set_visible_child_name("empty")
                return

            for item in self.items:
                self.list_box.append(self._build_card(item))
            self.stack.set_visible_child_name("list")

        def _build_card(self, item: StagedItem) -> Gtk.Widget:
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            card.add_css_class("shelf-card")
            card.set_vexpand(False)
            card.set_valign(Gtk.Align.START)
            if item.busy_text:
                card.add_css_class("busy")

            drag = Gtk.DragSource()
            drag.set_actions(Gdk.DragAction.COPY)
            drag_state = {"cancelled": False}

            def on_prepare(_src, _x, _y):
                return build_file_content_provider([item.path])

            def on_begin(src, _drag):
                drag_state["cancelled"] = False
                if item.thumb_texture is not None:
                    src.set_icon(item.thumb_texture, 20, 20)

            def on_cancel(_src, _drag, _reason):
                drag_state["cancelled"] = True
                return False

            def on_end(_src, _drag, _delete_data):
                if not drag_state["cancelled"] and not self.keep_mode:
                    self.remove_item(item, close_if_empty=True, delete_temp=False)

            drag.connect("prepare", on_prepare)
            drag.connect("drag-begin", on_begin)
            drag.connect("drag-cancel", on_cancel)
            drag.connect("drag-end", on_end)
            card.add_controller(drag)

            dbl = Gtk.GestureClick()
            dbl.connect("pressed", lambda _g, n_press, _x, _y: self._open_item(item) if n_press == 2 else None)
            card.add_controller(dbl)

            thumb_box = Gtk.Box()
            thumb_box.add_css_class("shelf-thumb-box")
            thumb_box.set_size_request(40, 40)
            thumb_box.set_hexpand(False)
            thumb_box.set_vexpand(False)
            thumb_box.set_halign(Gtk.Align.START)
            thumb_box.set_valign(Gtk.Align.CENTER)
            if item.thumb_texture is not None:
                pic = Gtk.Picture.new_for_paintable(item.thumb_texture)
                pic.set_size_request(40, 40)
                pic.set_hexpand(False)
                pic.set_vexpand(False)
                pic.set_content_fit(Gtk.ContentFit.COVER)
                thumb_box.append(pic)
            else:
                glyph = Gtk.Label(label=kind_glyph(item.kind))
                glyph.add_css_class("shelf-thumb-glyph")
                glyph.set_size_request(40, 40)
                glyph.set_halign(Gtk.Align.CENTER)
                glyph.set_valign(Gtk.Align.CENTER)
                thumb_box.append(glyph)
            card.append(thumb_box)

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            info.set_hexpand(True)
            info.set_halign(Gtk.Align.FILL)
            info.set_valign(Gtk.Align.CENTER)

            name_lbl = Gtk.Label(label=os.path.basename(item.path) or item.path)
            name_lbl.add_css_class("shelf-card-name")
            name_lbl.set_xalign(0.0)
            name_lbl.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            name_lbl.set_max_width_chars(24)
            info.append(name_lbl)

            if item.busy_text:
                meta_txt = item.busy_text
            else:
                parent_name = os.path.basename(os.path.dirname(item.path)) or "/"
                try:
                    sz = "DIR" if item.kind == "dir" else human_size(os.path.getsize(item.path))
                except OSError:
                    sz = "?"
                meta_txt = f"{parent_name} | {sz}"
            meta_lbl = Gtk.Label(label=meta_txt)
            meta_lbl.add_css_class("shelf-card-meta")
            meta_lbl.set_xalign(0.0)
            meta_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            info.append(meta_lbl)
            card.append(info)

            actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            actions.set_hexpand(False)
            actions.set_halign(Gtk.Align.END)
            actions.set_valign(Gtk.Align.CENTER)

            if item.kind == "video" and shutil.which(TOOLS["shrink"]):
                shrink_btn = Gtk.Button(label="S")
                shrink_btn.add_css_class("ms-btn")
                shrink_btn.set_tooltip_text(f"Shrink video ({TOOLS['shrink']})")
                shrink_btn.set_sensitive(item.busy_text is None)
                shrink_btn.connect("clicked", lambda *_: self._shrink_video(item))
                actions.append(shrink_btn)
            elif item.kind == "image" and shutil.which(TOOLS["annotate"]):
                ann_btn = Gtk.Button(label="A")
                ann_btn.add_css_class("ms-btn")
                ann_btn.set_tooltip_text(f"Annotate image ({TOOLS['annotate']})")
                ann_btn.set_sensitive(item.busy_text is None)
                ann_btn.connect("clicked", lambda *_: self._annotate_image(item))
                actions.append(ann_btn)

            rm_btn = Gtk.Button(label="x")
            rm_btn.add_css_class("ms-btn-danger")
            rm_btn.set_tooltip_text("Remove from shelf")
            rm_btn.connect("clicked", lambda *_: self.remove_item(item))
            actions.append(rm_btn)

            card.append(actions)
            return card

    app = SquaredropApp()
    return app.run(argv)


def main() -> int:
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print("Usage: squaredrop [--toggle | --add-clipboard | --version | PATH...]")
        return 0
    if any(a in ("-V", "--version") for a in sys.argv[1:]):
        print(f"squaredrop {__version__}")
        return 0
    return run_gui(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
