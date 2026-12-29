#!/usr/bin/env python3
"""ghdesk — Lightweight native WebKit2GTK desktop wrapper for GitHub.

Features:
- Persistent WebKit2GTK session (sign in once inside the app)
- Main-browser OAuth integration via `gh` CLI (`gh auth login --web`)
- Live unread notifications polling, tray badge, and desktop notifications
- Smart URL routing (GitHub stays in-app; external links open in main browser)
- Quick Jump command palette (Ctrl+K) with live repo lookup via `gh api`
- Dark-matched GTK3 HeaderBar, keyboard shortcuts, zoom & window persistence
- Single-instance Gtk.Application with close-to-tray (Ctrl+Q to quit)
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
gi.require_version("AyatanaAppIndicator3", "0.1")
gi.require_version("Notify", "0.7")

from gi.repository import (
    AyatanaAppIndicator3,
    Gdk,
    Gio,
    GLib,
    Gtk,
    Notify,
    WebKit2,
)

APP_ID = "io.github.ghdesk"
APP_NAME = "GitHub"
DEFAULT_URL = "https://github.com"

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "ghdesk"
DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "ghdesk"
CONFIG_FILE = CONFIG_DIR / "config.json"
ICON_PATH = (
    Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    / "icons/hicolor/scalable/apps/ghdesk.svg"
)

ALLOWED_SUFFIXES = (
    "github.com",
    "githubusercontent.com",
    "githubassets.com",
    "github.dev",
    "githubstatus.com",
    "github.io",
)

HEADER_CSS = b"""
headerbar.ghdesk-header {
    background-color: #0d1117;
    border-bottom: 1px solid #21262d;
    min-height: 40px;
    padding: 2px 8px;
}
headerbar.ghdesk-header button {
    border-radius: 6px;
    padding: 2px 7px;
    min-height: 26px;
    color: #c9d1d9;
}
headerbar.ghdesk-header button:hover {
    background-color: #21262d;
}
.ghdesk-badge {
    background-color: #1f6feb;
    color: #ffffff;
    border-radius: 10px;
    padding: 1px 7px;
    font-size: 11px;
    font-weight: 600;
}
.ghdesk-url-btn {
    background-color: #161b22;
    border: 1px solid #30363d;
    border-radius: 6px;
    padding: 2px 12px;
    color: #8b949e;
    font-size: 12px;
}
.ghdesk-url-btn:hover {
    background-color: #1f242c;
    color: #e6edf3;
}
dialog.ghdesk-palette, window.ghdesk-palette {
    background-color: #161b22;
    border: 1px solid #30363d;
}
.ghdesk-palette entry {
    background-color: #0d1117;
    color: #e6edf3;
    border: 1px solid #30363d;
    border-radius: 6px;
    padding: 8px 10px;
    font-size: 14px;
}
.ghdesk-palette list {
    background-color: #161b22;
}
.ghdesk-palette row {
    padding: 8px 12px;
    border-radius: 6px;
}
.ghdesk-palette row:selected {
    background-color: #1f6feb;
    color: #ffffff;
}
"""

QUICK_ITEMS = [
    ("Home", "https://github.com", "Dashboard & feed"),
    ("Notifications", "https://github.com/notifications", "Unread & participating"),
    ("Issues", "https://github.com/issues", "Assigned, created, mentioned"),
    ("Pull Requests", "https://github.com/pulls", "Open reviews & PRs"),
    ("Stars", "https://github.com/stars", "Starred repositories"),
    ("Explore", "https://github.com/explore", "Discover repositories"),
    ("Gists", "https://gist.github.com", "Code snippets"),
    ("Settings", "https://github.com/settings/profile", "Account settings"),
]


def load_config() -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "width": 1280,
        "height": 860,
        "zoom": 1.0,
        "poll_seconds": 60,
        "close_to_tray": True,
    }
    try:
        if CONFIG_FILE.is_file():
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update(data)
    except Exception:
        pass
    return defaults


def save_config(cfg: dict[str, Any]) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    except Exception:
        pass


def is_github_url(url: str) -> bool:
    if not url:
        return True
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme in ("about", "data", "blob", "javascript"):
        return True
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    return any(host == suffix or host.endswith("." + suffix) for suffix in ALLOWED_SUFFIXES)


def normalize_target(text: str) -> str:
    raw = text.strip()
    if not raw:
        return DEFAULT_URL
    if raw.startswith(("http://", "https://")):
        return raw
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", raw):
        return f"https://github.com/{raw}"
    if "." in raw and " " not in raw:
        return f"https://{raw}"
    return f"https://github.com/search?q={urllib.parse.quote(raw)}"


def get_gh_token() -> str | None:
    try:
        res = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            tok = res.stdout.strip()
            return tok or None
    except Exception:
        pass
    return None


def open_in_browser(url: str) -> None:
    if not url:
        return
    try:
        subprocess.Popen(
            ["xdg-open", url],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        pass


def api_url_to_web_url(api_url: str, fallback: str = "https://github.com/notifications") -> str:
    if not api_url:
        return fallback
    # Convert https://api.github.com/repos/owner/repo/pulls/12 -> https://github.com/owner/repo/pull/12
    m = re.match(r"^https://api\.github\.com/repos/([^/]+/[^/]+)/pulls/(\d+)$", api_url)
    if m:
        return f"https://github.com/{m.group(1)}/pull/{m.group(2)}"
    m = re.match(r"^https://api\.github\.com/repos/([^/]+/[^/]+)/issues/(\d+)$", api_url)
    if m:
        return f"https://github.com/{m.group(1)}/issues/{m.group(2)}"
    m = re.match(r"^https://api\.github\.com/repos/([^/]+/[^/]+)/commits/([0-9a-f]+)$", api_url)
    if m:
        return f"https://github.com/{m.group(1)}/commit/{m.group(2)}"
    m = re.match(r"^https://api\.github\.com/repos/([^/]+/[^/]+)/releases/(\d+)$", api_url)
    if m:
        return f"https://github.com/{m.group(1)}/releases"
    return fallback


class QuickJumpDialog(Gtk.Dialog):
    def __init__(self, parent: Gtk.Window, repos: list[str], current_url: str):
        super().__init__(title="Quick Jump", transient_for=parent, flags=0)
        self.set_modal(True)
        self.set_decorated(False)
        self.set_default_size(540, 380)
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        self.get_style_context().add_class("ghdesk-palette")

        self.selected_url: str | None = None
        self._items: list[tuple[str, str, str]] = list(QUICK_ITEMS)
        for repo in repos:
            self._items.append((repo, f"https://github.com/{repo}", "Repository"))

        box = self.get_content_area()
        box.set_spacing(8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)

        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("Jump to page, owner/repo, URL, or search…")
        self.entry.connect("changed", self._on_filter)
        self.entry.connect("activate", self._on_activate)
        box.pack_start(self.entry, False, False, 0)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        box.pack_start(scroller, True, True, 0)

        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.connect("row-activated", self._on_row_activated)
        scroller.add(self.listbox)

        hint = Gtk.Label(
            label=f"Enter to jump · Esc to close · Current: {current_url.replace('https://', '')}"
        )
        hint.set_xalign(0)
        hint.set_opacity(0.6)
        hint.set_ellipsize(3)  # END
        box.pack_start(hint, False, False, 0)

        self.connect("key-press-event", self._on_key)
        self._populate("")
        self.show_all()
        self.entry.grab_focus()

    def _populate(self, query: str) -> None:
        for child in self.listbox.get_children():
            self.listbox.remove(child)
        q = query.strip().lower()
        matches = [
            it for it in self._items if not q or q in it[0].lower() or q in it[2].lower() or q in it[1].lower()
        ][:30]
        if not matches and q:
            target = normalize_target(query)
            matches = [(f"Open: {target}", target, "Navigate or search")]
        for title, url, sub in matches:
            row = Gtk.ListBoxRow()
            row._gh_url = url  # type: ignore[attr-defined]
            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            lbl = Gtk.Label(label=title, xalign=0)
            lbl.set_hexpand(True)
            sub_lbl = Gtk.Label(label=sub, xalign=1)
            sub_lbl.set_opacity(0.6)
            hbox.pack_start(lbl, True, True, 0)
            hbox.pack_start(sub_lbl, False, False, 0)
            row.add(hbox)
            self.listbox.add(row)
        self.listbox.show_all()
        first = self.listbox.get_row_at_index(0)
        if first:
            self.listbox.select_row(first)

    def _on_filter(self, entry: Gtk.Entry) -> None:
        self._populate(entry.get_text())

    def _on_activate(self, entry: Gtk.Entry) -> None:
        row = self.listbox.get_selected_row()
        if row and hasattr(row, "_gh_url"):
            self.selected_url = row._gh_url  # type: ignore[attr-defined]
        else:
            self.selected_url = normalize_target(entry.get_text())
        self.response(Gtk.ResponseType.OK)

    def _on_row_activated(self, _lb: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        self.selected_url = getattr(row, "_gh_url", DEFAULT_URL)
        self.response(Gtk.ResponseType.OK)

    def _on_key(self, _w: Gtk.Widget, event: Gdk.EventKey) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            self.response(Gtk.ResponseType.CANCEL)
            return True
        if event.keyval in (Gdk.KEY_Down, Gdk.KEY_Up):
            rows = self.listbox.get_children()
            if not rows:
                return False
            cur = self.listbox.get_selected_row()
            idx = rows.index(cur) if cur in rows else 0
            idx = min(len(rows) - 1, idx + 1) if event.keyval == Gdk.KEY_Down else max(0, idx - 1)
            self.listbox.select_row(rows[idx])
            rows[idx].grab_focus()
            self.entry.grab_focus_without_selecting()
            return True
        return False


class GitHubDesktopApp(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.cfg = load_config()
        self.window: Gtk.ApplicationWindow | None = None
        self.webview: WebKit2.WebView | None = None
        self.url_btn: Gtk.Button | None = None
        self.notif_btn: Gtk.Button | None = None
        self.notif_badge: Gtk.Label | None = None
        self.indicator: AyatanaAppIndicator3.Indicator | None = None
        self.tray_status_item: Gtk.MenuItem | None = None
        self.unread_count = 0
        self._last_modified: str | None = None
        self._seen_notif_ids: set[str] = set()
        self._repos_cache: list[str] = []
        self._quitting = False
        self._poll_timer_id: int | None = None
        self._initial_url = DEFAULT_URL
        self._token_login: str | None = None

        Notify.init(APP_NAME)

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        args = command_line.get_arguments()[1:]
        target_url = None
        for arg in args:
            if arg.startswith(("http://", "https://")):
                target_url = arg
                break
        if self.window is None:
            if target_url:
                self._initial_url = target_url
            self.activate()
        else:
            if target_url:
                self.navigate(target_url)
            self.show_window()
        return 0

    def do_activate(self) -> None:
        if self.window is not None:
            self.show_window()
            return
        self._apply_theme()
        self._build_window()
        self._build_tray()
        self._start_polling()
        self._refresh_repos_async()

    def _apply_theme(self) -> None:
        settings = Gtk.Settings.get_default()
        if settings:
            settings.set_property("gtk-application-prefer-dark-theme", True)
        provider = Gtk.CssProvider()
        provider.load_from_data(HEADER_CSS)
        screen = Gdk.Screen.get_default()
        if screen:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _build_window(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)

        self.window = Gtk.ApplicationWindow(application=self, title=APP_NAME)
        self.window.set_default_size(int(self.cfg["width"]), int(self.cfg["height"]))
        self.window.set_wmclass("ghdesk", "ghdesk")
        if ICON_PATH.is_file():
            self.window.set_icon_from_file(str(ICON_PATH))

        # Persistent WebKit2GTK data manager & cookie store
        data_mgr = WebKit2.WebsiteDataManager(
            base_data_directory=str(DATA_DIR / "webkit-data"),
            base_cache_directory=str(DATA_DIR / "webkit-cache"),
        )
        cookie_mgr = data_mgr.get_cookie_manager()
        cookie_mgr.set_persistent_storage(
            str(DATA_DIR / "cookies.sqlite"),
            WebKit2.CookiePersistentStorage.SQLITE,
        )
        cookie_mgr.set_accept_policy(WebKit2.CookieAcceptPolicy.ALWAYS)

        context = WebKit2.WebContext.new_with_website_data_manager(data_mgr)
        context.set_cache_model(WebKit2.CacheModel.WEB_BROWSER)

        self.webview = WebKit2.WebView.new_with_context(context)
        ws = self.webview.get_settings()
        ws.set_enable_developer_extras(True)
        ws.set_enable_javascript(True)
        ws.set_enable_webgl(True)
        ws.set_enable_smooth_scrolling(True)
        ws.set_enable_back_forward_navigation_gestures(True)
        ws.set_enable_tabs_to_links(True)
        ws.set_user_agent(ws.get_user_agent() + " ghdesk/1.0")
        self.webview.set_zoom_level(float(self.cfg["zoom"]))

        self.webview.connect("decide-policy", self._on_decide_policy)
        self.webview.connect("create", self._on_create_window)
        self.webview.connect("notify::title", self._on_title_changed)
        self.webview.connect("notify::uri", self._on_uri_changed)

        header = self._build_headerbar()
        self.window.set_titlebar(header)
        self.window.add(self.webview)
        self.window.connect("delete-event", self._on_delete_event)
        self.window.connect("key-press-event", self._on_key_press)
        self.window.connect("configure-event", self._on_configure)

        self.webview.load_uri(self._initial_url)
        self.window.show_all()

    def _build_headerbar(self) -> Gtk.HeaderBar:
        hb = Gtk.HeaderBar()
        hb.set_show_close_button(True)
        hb.get_style_context().add_class("ghdesk-header")

        # Left navigation buttons
        back_btn = Gtk.Button.new_from_icon_name("go-previous-symbolic", Gtk.IconSize.BUTTON)
        back_btn.set_tooltip_text("Back (Alt+Left)")
        back_btn.connect("clicked", lambda *_: self.webview and self.webview.go_back())
        hb.pack_start(back_btn)

        fwd_btn = Gtk.Button.new_from_icon_name("go-next-symbolic", Gtk.IconSize.BUTTON)
        fwd_btn.set_tooltip_text("Forward (Alt+Right)")
        fwd_btn.connect("clicked", lambda *_: self.webview and self.webview.go_forward())
        hb.pack_start(fwd_btn)

        reload_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        reload_btn.set_tooltip_text("Reload (Ctrl+R)")
        reload_btn.connect("clicked", lambda *_: self.webview and self.webview.reload())
        hb.pack_start(reload_btn)

        # Center clickable URL / Quick Jump pill
        self.url_btn = Gtk.Button(label="github.com  ·  Ctrl+K")
        self.url_btn.get_style_context().add_class("ghdesk-url-btn")
        self.url_btn.set_tooltip_text("Quick Jump (Ctrl+K)")
        self.url_btn.connect("clicked", lambda *_: self.open_quick_jump())
        hb.set_custom_title(self.url_btn)

        # Right: Notifications button + live unread badge
        self.notif_btn = Gtk.Button()
        self.notif_btn.set_tooltip_text("Notifications (Ctrl+N)")
        nbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        nicon = Gtk.Image.new_from_icon_name("notifications-symbolic", Gtk.IconSize.BUTTON)
        self.notif_badge = Gtk.Label(label="")
        self.notif_badge.get_style_context().add_class("ghdesk-badge")
        self.notif_badge.set_no_show_all(True)
        nbox.pack_start(nicon, False, False, 0)
        nbox.pack_start(self.notif_badge, False, False, 0)
        self.notif_btn.add(nbox)
        self.notif_btn.connect("clicked", lambda *_: self.navigate("https://github.com/notifications"))
        hb.pack_end(self.notif_btn)

        # Open current page in main browser
        ext_btn = Gtk.Button.new_from_icon_name("external-link-symbolic", Gtk.IconSize.BUTTON)
        ext_btn.set_tooltip_text("Open current page in main browser (Ctrl+O)")
        ext_btn.connect("clicked", lambda *_: self.open_current_external())
        hb.pack_end(ext_btn)

        # Hamburger menu
        menu_btn = Gtk.MenuButton()
        menu_btn.set_image(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON))
        menu_btn.set_tooltip_text("Menu")
        menu_btn.set_popup(self._build_app_menu())
        hb.pack_end(menu_btn)

        return hb

    def _build_app_menu(self) -> Gtk.Menu:
        menu = Gtk.Menu()

        def add_item(label: str, cb: Any) -> Gtk.MenuItem:
            item = Gtk.MenuItem(label=label)
            item.connect("activate", cb)
            menu.append(item)
            return item

        add_item("Quick Jump (Ctrl+K)", lambda *_: self.open_quick_jump())
        add_item("Home", lambda *_: self.navigate(DEFAULT_URL))
        add_item("Issues", lambda *_: self.navigate("https://github.com/issues"))
        add_item("Pull Requests", lambda *_: self.navigate("https://github.com/pulls"))
        add_item("Notifications", lambda *_: self.navigate("https://github.com/notifications"))
        menu.append(Gtk.SeparatorMenuItem())
        add_item("Connect / Login via Main Browser (gh auth)…", lambda *_: self.launch_browser_oauth())
        add_item("Refresh Notifications Now", lambda *_: self.poll_notifications_async(force=True))
        add_item("Open Current Page in Main Browser", lambda *_: self.open_current_external())
        menu.append(Gtk.SeparatorMenuItem())
        add_item("Zoom In (Ctrl++)", lambda *_: self.adjust_zoom(0.1))
        add_item("Zoom Out (Ctrl+-)", lambda *_: self.adjust_zoom(-0.1))
        add_item("Reset Zoom (Ctrl+0)", lambda *_: self.set_zoom(1.0))
        add_item("Developer Tools (F12)", lambda *_: self.toggle_devtools())
        menu.append(Gtk.SeparatorMenuItem())
        add_item("Quit GitHub (Ctrl+Q)", lambda *_: self.quit_app())

        menu.show_all()
        return menu

    def _build_tray(self) -> None:
        icon_name = str(ICON_PATH) if ICON_PATH.is_file() else "web-browser"
        self.indicator = AyatanaAppIndicator3.Indicator.new(
            APP_ID,
            icon_name,
            AyatanaAppIndicator3.IndicatorCategory.APPLICATION_STATUS,
        )
        self.indicator.set_status(AyatanaAppIndicator3.IndicatorStatus.ACTIVE)
        self.indicator.set_title(APP_NAME)

        tray_menu = Gtk.Menu()

        show_item = Gtk.MenuItem(label="Show GitHub")
        show_item.connect("activate", lambda *_: self.show_window())
        tray_menu.append(show_item)

        self.tray_status_item = Gtk.MenuItem(label="Notifications: checking…")
        self.tray_status_item.connect("activate", lambda *_: (self.navigate("https://github.com/notifications"), self.show_window()))
        tray_menu.append(self.tray_status_item)

        tray_menu.append(Gtk.SeparatorMenuItem())
        for label, url in (
            ("Home", DEFAULT_URL),
            ("Issues", "https://github.com/issues"),
            ("Pull Requests", "https://github.com/pulls"),
            ("Notifications", "https://github.com/notifications"),
        ):
            it = Gtk.MenuItem(label=label)
            it.connect("activate", lambda _w, u=url: (self.navigate(u), self.show_window()))
            tray_menu.append(it)

        tray_menu.append(Gtk.SeparatorMenuItem())
        ext_item = Gtk.MenuItem(label="Open in Main Browser")
        ext_item.connect("activate", lambda *_: self.open_current_external())
        tray_menu.append(ext_item)

        quit_item = Gtk.MenuItem(label="Quit")
        quit_item.connect("activate", lambda *_: self.quit_app())
        tray_menu.append(quit_item)

        tray_menu.show_all()
        self.indicator.set_menu(tray_menu)

    def _on_decide_policy(
        self,
        _wv: WebKit2.WebView,
        decision: WebKit2.PolicyDecision,
        decision_type: WebKit2.PolicyDecisionType,
    ) -> bool:
        if decision_type in (
            WebKit2.PolicyDecisionType.NAVIGATION_ACTION,
            WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION,
        ):
            nav = decision.get_navigation_action()  # type: ignore[attr-defined]
            req = nav.get_request()
            uri = req.get_uri() if req else ""
            if uri and not is_github_url(uri):
                open_in_browser(uri)
                decision.ignore()
                return True
            if decision_type == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION and uri:
                self.navigate(uri)
                decision.ignore()
                return True
        return False

    def _on_create_window(
        self, _wv: WebKit2.WebView, nav_action: WebKit2.NavigationAction
    ) -> Gtk.Widget | None:
        req = nav_action.get_request()
        uri = req.get_uri() if req else ""
        if uri:
            if is_github_url(uri):
                self.navigate(uri)
            else:
                open_in_browser(uri)
        return None

    def _on_title_changed(self, wv: WebKit2.WebView, _param: Any) -> None:
        self._update_window_title(wv.get_title() or APP_NAME)

    def _on_uri_changed(self, wv: WebKit2.WebView, _param: Any) -> None:
        uri = wv.get_uri() or DEFAULT_URL
        if self.url_btn:
            short = re.sub(r"^https?://", "", uri)
            if len(short) > 52:
                short = short[:49] + "…"
            self.url_btn.set_label(f"{short}  ·  Ctrl+K")

    def _update_window_title(self, page_title: str) -> None:
        if not self.window:
            return
        prefix = f"({self.unread_count}) " if self.unread_count > 0 else ""
        self.window.set_title(f"{prefix}{page_title}")

    def _on_delete_event(self, _w: Gtk.Widget, _ev: Gdk.Event) -> bool:
        if not self._quitting and self.cfg.get("close_to_tray", True):
            self.window.hide()  # type: ignore[union-attr]
            return True
        self._save_state()
        return False

    def _on_configure(self, w: Gtk.Window, _ev: Gdk.EventConfigure) -> bool:
        width, height = w.get_size()
        if width > 300 and height > 200:
            self.cfg["width"] = width
            self.cfg["height"] = height
        return False

    def _on_key_press(self, _w: Gtk.Widget, event: Gdk.EventKey) -> bool:
        state = event.state & Gtk.accelerator_get_default_mod_mask()
        ctrl = state == Gdk.ModifierType.CONTROL_MASK
        ctrl_shift = state == (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK)
        alt = state == Gdk.ModifierType.MOD1_MASK
        kv = event.keyval

        if ctrl and kv in (Gdk.KEY_k, Gdk.KEY_l):
            self.open_quick_jump()
            return True
        if (ctrl and kv == Gdk.KEY_r) or kv == Gdk.KEY_F5:
            if self.webview:
                self.webview.reload()
            return True
        if ctrl_shift and kv in (Gdk.KEY_R, Gdk.KEY_r):
            if self.webview:
                self.webview.reload_bypass_cache()
            return True
        if alt and kv == Gdk.KEY_Left:
            if self.webview:
                self.webview.go_back()
            return True
        if alt and kv == Gdk.KEY_Right:
            if self.webview:
                self.webview.go_forward()
            return True
        if ctrl and kv == Gdk.KEY_n:
            self.navigate("https://github.com/notifications")
            return True
        if ctrl and kv == Gdk.KEY_o:
            self.open_current_external()
            return True
        if ctrl and kv in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self.adjust_zoom(0.1)
            return True
        if ctrl and kv in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
            self.adjust_zoom(-0.1)
            return True
        if ctrl and kv in (Gdk.KEY_0, Gdk.KEY_KP_0):
            self.set_zoom(1.0)
            return True
        if kv == Gdk.KEY_F12 or (ctrl_shift and kv in (Gdk.KEY_I, Gdk.KEY_i)):
            self.toggle_devtools()
            return True
        if ctrl and kv == Gdk.KEY_w:
            if self.window:
                self.window.hide()
            return True
        if ctrl and kv == Gdk.KEY_q:
            self.quit_app()
            return True
        return False

    def navigate(self, url: str) -> None:
        if self.webview:
            self.webview.load_uri(url)

    def show_window(self) -> None:
        if self.window:
            self.window.deiconify()
            self.window.show()
            self.window.present()

    def open_current_external(self) -> None:
        if self.webview:
            open_in_browser(self.webview.get_uri() or DEFAULT_URL)

    def adjust_zoom(self, delta: float) -> None:
        if self.webview:
            self.set_zoom(self.webview.get_zoom_level() + delta)

    def set_zoom(self, level: float) -> None:
        level = max(0.5, min(2.5, round(level, 2)))
        self.cfg["zoom"] = level
        if self.webview:
            self.webview.set_zoom_level(level)
        save_config(self.cfg)

    def toggle_devtools(self) -> None:
        if self.webview:
            insp = self.webview.get_inspector()
            insp.show()

    def open_quick_jump(self) -> None:
        if not self.window:
            return
        cur = self.webview.get_uri() if self.webview else DEFAULT_URL
        dlg = QuickJumpDialog(self.window, self._repos_cache, cur or DEFAULT_URL)
        resp = dlg.run()
        target = dlg.selected_url
        dlg.destroy()
        if resp == Gtk.ResponseType.OK and target:
            self.navigate(target)

    def launch_browser_oauth(self) -> None:
        """Open GitHub's official OAuth device flow in the user's main browser via `gh`."""
        def worker() -> None:
            try:
                proc = subprocess.Popen(
                    ["x-terminal-emulator", "-e", "gh", "auth", "login", "--web"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                proc.wait()
            except FileNotFoundError:
                for term in ("konsole", "gnome-terminal", "alacritty", "kitty", "xterm"):
                    try:
                        cmd = [term, "-e", "gh", "auth", "login", "--web"]
                        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        break
                    except FileNotFoundError:
                        continue
            GLib.timeout_add_seconds(5, lambda: (self.poll_notifications_async(force=True), False)[1])

        threading.Thread(target=worker, daemon=True).start()

    def _start_polling(self) -> None:
        self.poll_notifications_async(force=True)
        interval = max(30, int(self.cfg.get("poll_seconds", 60)))
        self._poll_timer_id = GLib.timeout_add_seconds(
            interval, lambda: (self.poll_notifications_async(force=False), True)[1]
        )

    def _refresh_repos_async(self) -> None:
        def worker() -> None:
            token = get_gh_token()
            if not token:
                return
            try:
                req = urllib.request.Request(
                    "https://api.github.com/user/repos?sort=pushed&per_page=40",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                        "User-Agent": "ghdesk/1.0",
                    },
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    repos = [r["full_name"] for r in data if isinstance(r, dict) and "full_name" in r]
                    GLib.idle_add(self._set_repos, repos)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _set_repos(self, repos: list[str]) -> bool:
        self._repos_cache = repos
        return False

    def poll_notifications_async(self, force: bool = False) -> None:
        def worker() -> None:
            token = get_gh_token()
            if not token:
                GLib.idle_add(self._update_notif_ui, -1, [])
                return
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "ghdesk/1.0",
            }
            if self._last_modified and not force:
                headers["If-Modified-Since"] = self._last_modified
            try:
                req = urllib.request.Request(
                    "https://api.github.com/notifications?per_page=50",
                    headers=headers,
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    lm = resp.headers.get("Last-Modified")
                    if lm:
                        self._last_modified = lm
                    items = json.loads(resp.read().decode("utf-8"))
                    if isinstance(items, list):
                        GLib.idle_add(self._update_notif_ui, len(items), items)
            except urllib.error.HTTPError as e:
                if e.code == 304:
                    return
                if e.code in (401, 403):
                    GLib.idle_add(self._update_notif_ui, -1, [])
            except Exception:
                # Fail silently when offline
                return

        threading.Thread(target=worker, daemon=True).start()

    def _update_notif_ui(self, count: int, items: list[dict[str, Any]]) -> bool:
        if count < 0:
            self.unread_count = 0
            if self.notif_badge:
                self.notif_badge.hide()
            if self.tray_status_item:
                self.tray_status_item.set_label("Sign in via `gh auth login` for badges")
            if self.indicator:
                self.indicator.set_label("", "")
            return False

        is_initial = not self._seen_notif_ids and count > 0
        self.unread_count = count

        if self.notif_badge:
            if count > 0:
                self.notif_badge.set_text(str(count) if count < 100 else "99+")
                self.notif_badge.show()
            else:
                self.notif_badge.hide()

        if self.tray_status_item:
            self.tray_status_item.set_label(
                f"Unread Notifications: {count}" if count > 0 else "No Unread Notifications"
            )
        if self.indicator:
            self.indicator.set_label(str(count) if count > 0 else "", "99+")

        if self.webview:
            self._update_window_title(self.webview.get_title() or APP_NAME)

        # Send native desktop notification only for newly arrived items (not on startup burst)
        new_items = []
        for it in items:
            nid = str(it.get("id", ""))
            if nid and nid not in self._seen_notif_ids:
                self._seen_notif_ids.add(nid)
                if not is_initial:
                    new_items.append(it)
        for it in new_items[:3]:
            repo = (it.get("repository") or {}).get("full_name", "GitHub")
            subj = it.get("subject") or {}
            title = subj.get("title", "New notification")
            url = api_url_to_web_url(subj.get("url", ""))
            n = Notify.Notification.new(f"GitHub · {repo}", title, str(ICON_PATH) if ICON_PATH.is_file() else "dialog-information")
            n.add_action("open", "Open", lambda _n, _a, u=url: (self.navigate(u), self.show_window()))
            try:
                n.show()
            except Exception:
                pass
        return False

    def _save_state(self) -> None:
        save_config(self.cfg)

    def quit_app(self) -> None:
        self._quitting = True
        self._save_state()
        if self._poll_timer_id:
            GLib.source_remove(self._poll_timer_id)
            self._poll_timer_id = None
        Notify.uninit()
        self.quit()


def main() -> int:
    app = GitHubDesktopApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
