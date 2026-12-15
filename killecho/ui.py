import ctypes
import os
import threading
import tkinter as tk
from ctypes import wintypes
from datetime import datetime
from tkinter import font as tkfont
from tkinter import messagebox, ttk

import pyautogui
from PIL import Image, ImageTk

from . import __version__
from .config import AppConfig, ScreenRegion, load_config, save_config
from .detection import MatchResult, ScreenMatcher
from .fonts import register_bundled_font
from .heroes import Hero, discover_heroes
from .i18n import Translator
from .input import ChatSender
from .logging_setup import configure_logging
from .messages import MessagePool
from .monitor import KillMonitor
from .paths import resource_root


COLORS = {
    "background": "#0A090D",
    "surface": "#15121A",
    "surface_alt": "#1D1823",
    "surface_hover": "#2A2031",
    "border": "#5D2A73",
    "border_soft": "#3A2942",
    "purple": "#9B4DB4",
    "purple_hover": "#B861CF",
    "lime": "#B7E832",
    "lime_dark": "#7FA51A",
    "lime_hover": "#CBF45A",
    "text": "#F4F1F7",
    "start_button_text": "#25102E",
    "selected_button_text": "#FFFFFF",
    "disabled_button_text": "#6D6870",
    "muted": "#A8A1AE",
    "danger": "#F15B64",
    "danger_hover": "#FF747C",
}
MAX_EVENT_LOG_LINES = 500
TEST_BUTTON_ACTIVE_MS = 800
# Keep the largest frame first: Tk uses the first image as its primary icon on
# some Windows builds, while the remaining sizes cover common DPI scales.
WINDOW_ICON_SIZES = (256, 128, 96, 64, 56, 48, 40, 32, 28, 24, 20, 16)


def _colorref(hex_color: str) -> int:
    red = int(hex_color[1:3], 16)
    green = int(hex_color[3:5], 16)
    blue = int(hex_color[5:7], 16)
    return red | (green << 8) | (blue << 16)


def set_windows_app_identity() -> None:
    """Give source and packaged launches the same Windows taskbar identity."""
    if os.name != "nt":
        return
    try:
        shell32 = ctypes.windll.shell32
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = (wintypes.LPCWSTR,)
        shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
        shell32.SetCurrentProcessExplicitAppUserModelID("KillEcho.Desktop")
    except (AttributeError, OSError):
        return


def _native_window_handle(window: tk.Tk | tk.Toplevel) -> int:
    """Return the outer native window handle used by the Windows shell."""
    child_handle = window.winfo_id()
    user32 = ctypes.windll.user32
    user32.GetParent.argtypes = (wintypes.HWND,)
    user32.GetParent.restype = wintypes.HWND
    return user32.GetParent(child_handle) or child_handle


def apply_window_chrome(window: tk.Tk | tk.Toplevel) -> None:
    """Color the native Windows frame while preserving standard window behavior."""
    if os.name != "nt":
        return
    try:
        window.update_idletasks()
        dwmapi = ctypes.windll.dwmapi
        dwmapi.DwmSetWindowAttribute.argtypes = (
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        )
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
        window_handle = _native_window_handle(window)
        attributes = (
            (20, 1),  # DWMWA_USE_IMMERSIVE_DARK_MODE
            (34, _colorref(COLORS["border"])),  # DWMWA_BORDER_COLOR
            (35, _colorref(COLORS["border"])),  # DWMWA_CAPTION_COLOR
            (36, _colorref(COLORS["text"])),  # DWMWA_TEXT_COLOR
        )
        for attribute, raw_value in attributes:
            value = ctypes.c_int(raw_value)
            dwmapi.DwmSetWindowAttribute(
                window_handle,
                attribute,
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
    except (AttributeError, OSError, tk.TclError):
        return


def apply_frameless_window_style(
    window: tk.Tk | tk.Toplevel,
    show_in_taskbar: bool = True,
) -> None:
    """Keep native taskbar and resize behavior without a Windows title bar."""
    if os.name != "nt":
        return
    try:
        window.update_idletasks()
        window_handle = _native_window_handle(window)
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi

        get_window_long = user32.GetWindowLongPtrW
        set_window_long = user32.SetWindowLongPtrW
        get_window_long.argtypes = (wintypes.HWND, ctypes.c_int)
        get_window_long.restype = ctypes.c_ssize_t
        set_window_long.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
        set_window_long.restype = ctypes.c_ssize_t

        style = get_window_long(window_handle, -16)  # GWL_STYLE
        style &= ~(0x00C00000 | 0x00040000)  # WS_CAPTION | WS_THICKFRAME
        style |= 0x000B0000  # WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
        set_window_long(window_handle, -16, style)

        extended_style = get_window_long(window_handle, -20)  # GWL_EXSTYLE
        if show_in_taskbar:
            extended_style |= 0x00040000  # WS_EX_APPWINDOW
        else:
            extended_style &= ~0x00040000
        extended_style &= ~(
            0x00000001  # WS_EX_DLGMODALFRAME
            | 0x00000080  # WS_EX_TOOLWINDOW
            | 0x00000100  # WS_EX_WINDOWEDGE
            | 0x00000200  # WS_EX_CLIENTEDGE
            | 0x00020000  # WS_EX_STATICEDGE
        )
        set_window_long(window_handle, -20, extended_style)

        user32.SetWindowPos.argtypes = (
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        )
        user32.SetWindowPos.restype = wintypes.BOOL
        user32.SetWindowPos(
            window_handle,
            None,
            0,
            0,
            0,
            0,
            0x0027,  # FRAMECHANGED | NOACTIVATE | NOMOVE | NOSIZE
        )

        dwmapi.DwmSetWindowAttribute.argtypes = (
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        )
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
        border_color = ctypes.c_uint32(_colorref(COLORS["background"]))
        dwmapi.DwmSetWindowAttribute(
            window_handle,
            34,  # DWMWA_BORDER_COLOR
            ctypes.byref(border_color),
            ctypes.sizeof(border_color),
        )
    except (AttributeError, OSError, tk.TclError):
        return


def schedule_frameless_window_style(
    window: tk.Tk | tk.Toplevel,
    show_in_taskbar: bool = True,
) -> None:
    """Remove the native title bar and restore shell styles after mapping."""
    if os.name != "nt":
        return
    window.overrideredirect(True)

    def refresh(event: tk.Event | None = None) -> None:
        if event is not None and event.widget is not window:
            return
        try:
            window.after_idle(lambda: apply_frameless_window_style(window, show_in_taskbar))
            window.after(200, lambda: apply_frameless_window_style(window, show_in_taskbar))
        except tk.TclError:
            return

    window.bind("<Map>", refresh, add="+")
    refresh()


def schedule_window_chrome(window: tk.Tk | tk.Toplevel) -> None:
    """Reapply native colors after Windows maps or recreates a window frame."""

    def refresh(event: tk.Event | None = None) -> None:
        if event is not None and event.widget is not window:
            return
        try:
            window.after_idle(lambda: apply_window_chrome(window))
            window.after(200, lambda: apply_window_chrome(window))
        except tk.TclError:
            return

    window.bind("<Map>", refresh, add="+")
    refresh()


def is_numeric_input(candidate: str) -> bool:
    """Allow an empty edit state or non-negative ASCII integer input."""
    return candidate == "" or (candidate.isascii() and candidate.isdecimal())


def select_overlay_label(
    full_label: str,
    available_width: int,
    measure,
    medium_label: str = "KILLECHO SCAN AREA",
    short_label: str = "SCAN AREA",
) -> str | None:
    """Choose the most informative scan-area label that fits without clipping."""
    for candidate in (full_label, medium_label, short_label):
        if measure(candidate) <= available_width:
            return candidate
    return None


class KillEchoApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.display_font = register_bundled_font()
        self.logger = configure_logging()
        self.window_icon_path = resource_root() / "assets" / "killecho.ico"
        self.window_icons = self._load_window_icons()
        self.native_icon_handles: dict[str, tuple[int, int]] = {}
        self.custom_window_frame = os.name == "nt"
        self.window_drag_offset = (0, 0)
        self.options_drag_offset = (0, 0)
        self.window_bindings_initialized = False
        self.heroes = discover_heroes()
        self.hero_by_display = {hero.display_name: hero for hero in self.heroes}
        self.hero_names = tuple(self.hero_by_display)
        self.last_selected_hero = ""
        self.hero_search_query = ""
        self.hero_popdown_key_command = ""
        default = AppConfig.default_for_screen(root.winfo_screenwidth(), root.winfo_screenheight())
        self.config = load_config(default)
        self.translator = Translator()
        self.monitor: KillMonitor | None = None
        self.test_button_active = False
        self.test_scan_in_progress = False
        self.test_button_after: str | None = None
        self.stopping = False
        self.portrait_image: ImageTk.PhotoImage | None = None
        self.region_overlay: tk.Toplevel | None = None
        self.region_overlay_after: str | None = None
        self.options_window: tk.Toplevel | None = None
        self.cooldown_var = tk.StringVar()
        self.poll_var = tk.StringVar()
        self.template_height_var = tk.StringVar()
        self.chat_hotkey_var = tk.StringVar()
        self.message_order_var = tk.StringVar(value="random")
        self.confidence_var = tk.DoubleVar(value=0.75)
        self.numeric_validation = (self.root.register(is_numeric_input), "%P")

        self.root.title(f"KillEcho {__version__}")
        self._apply_window_icon(self.root, use_as_default=True)
        self.root.geometry("940x720")
        self.root.minsize(860, 680)
        self.root.configure(bg=COLORS["background"])
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        if self.custom_window_frame:
            schedule_frameless_window_style(self.root)

        self._configure_styles()
        if self.custom_window_frame:
            self._build_window_title_bar()
        self._build_header()
        self._build_content()
        self._load_config_into_form()
        self._set_running(False)
        self._log_event(self.tr("log.ready", count=len(self.heroes)))

    def tr(self, key: str, **values: object) -> str:
        return self.translator.get(key, **values)

    def _load_window_icons(self) -> dict[int, ImageTk.PhotoImage]:
        try:
            with Image.open(resource_root() / "assets" / "killecho.png") as source:
                rgba = source.convert("RGBA")
                return {
                    size: ImageTk.PhotoImage(rgba.resize((size, size), Image.Resampling.LANCZOS))
                    for size in WINDOW_ICON_SIZES
                }
        except (OSError, tk.TclError) as error:
            self.logger.warning("Could not load the KillEcho window icon: %s", error)
            return {}

    def _apply_window_icon(
        self,
        window: tk.Tk | tk.Toplevel,
        use_as_default: bool = False,
    ) -> None:
        if self.window_icons:
            window.iconphoto(use_as_default, *self.window_icons.values())
        try:
            window.iconbitmap(str(self.window_icon_path))
        except (OSError, tk.TclError) as error:
            self.logger.warning("Could not apply the KillEcho taskbar icon: %s", error)
        if os.name == "nt":
            window.after(250, lambda: self._apply_native_window_icons(window))

    def _apply_native_window_icons(self, window: tk.Tk | tk.Toplevel) -> None:
        """Load DPI-matched ICO frames directly into the native Windows window."""
        try:
            if not window.winfo_exists():
                return
            user32 = ctypes.windll.user32
            window_handle = _native_window_handle(window)
            dpi = 96
            try:
                user32.GetDpiForWindow.argtypes = (wintypes.HWND,)
                user32.GetDpiForWindow.restype = wintypes.UINT
                dpi = user32.GetDpiForWindow(window_handle) or 96
            except AttributeError:
                pass
            small_size = max(16, round(16 * dpi / 96))
            large_size = max(32, round(32 * dpi / 96))

            user32.LoadImageW.argtypes = (
                wintypes.HINSTANCE,
                wintypes.LPCWSTR,
                wintypes.UINT,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.UINT,
            )
            user32.LoadImageW.restype = wintypes.HANDLE
            load_from_file = 0x0010
            small_icon = user32.LoadImageW(
                None,
                str(self.window_icon_path),
                1,
                small_size,
                small_size,
                load_from_file,
            )
            large_icon = user32.LoadImageW(
                None,
                str(self.window_icon_path),
                1,
                large_size,
                large_size,
                load_from_file,
            )
            if not small_icon or not large_icon:
                return

            user32.SendMessageW.argtypes = (
                wintypes.HWND,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPARAM,
            )
            user32.SendMessageW.restype = ctypes.c_ssize_t
            handles = {_native_window_handle(window), window.winfo_id()}
            for handle in handles:
                user32.SendMessageW(handle, 0x0080, 0, small_icon)  # WM_SETICON / ICON_SMALL
                user32.SendMessageW(handle, 0x0080, 1, large_icon)  # WM_SETICON / ICON_BIG

            key = str(window)
            previous = self.native_icon_handles.get(key)
            self.native_icon_handles[key] = (small_icon, large_icon)
            if previous:
                user32.DestroyIcon.argtypes = (wintypes.HANDLE,)
                for old_icon in previous:
                    if old_icon not in (small_icon, large_icon):
                        user32.DestroyIcon(old_icon)
        except (AttributeError, OSError, tk.TclError):
            return

    def _build_window_title_bar(self) -> None:
        title_bar = tk.Frame(self.root, bg=COLORS["background"], height=34)
        title_bar.pack(fill="x", side="top")
        title_bar.pack_propagate(False)

        icon_label = tk.Label(
            title_bar,
            image=self.window_icons.get(20),
            bg=COLORS["background"],
            borderwidth=0,
        )
        icon_label.pack(side="left", padx=(10, 7))
        title_label = tk.Label(
            title_bar,
            text=f"KillEcho {__version__}",
            bg=COLORS["background"],
            fg=COLORS["text"],
            font=("Segoe UI", 9),
        )
        title_label.pack(side="left")

        close_button = self._window_control_button(
            title_bar,
            "×",
            self._close,
            COLORS["danger"],
        )
        close_button.pack(side="right", fill="y")
        self.maximize_button = self._window_control_button(
            title_bar,
            "□",
            self._toggle_window_maximized,
            COLORS["surface_hover"],
        )
        self.maximize_button.pack(side="right", fill="y")
        minimize_button = self._window_control_button(
            title_bar,
            "—",
            self._minimize_window,
            COLORS["surface_hover"],
        )
        minimize_button.pack(side="right", fill="y")

        for widget in (title_bar, icon_label, title_label):
            widget.bind("<ButtonPress-1>", self._start_window_drag)
            widget.bind("<B1-Motion>", self._drag_window)
            widget.bind("<Double-Button-1>", self._toggle_window_maximized)
        if not self.window_bindings_initialized:
            self.root.bind("<Configure>", self._sync_maximize_button, add="+")
            self.window_bindings_initialized = True

    def _build_options_title_bar(self, window: tk.Toplevel) -> None:
        title_bar = tk.Frame(window, bg=COLORS["background"], height=34)
        title_bar.pack(fill="x", side="top")
        title_bar.pack_propagate(False)

        icon_label = tk.Label(
            title_bar,
            image=self.window_icons.get(20),
            bg=COLORS["background"],
            borderwidth=0,
        )
        icon_label.pack(side="left", padx=(10, 7))
        title_label = tk.Label(
            title_bar,
            text=self.tr("options.window_title"),
            bg=COLORS["background"],
            fg=COLORS["text"],
            font=("Segoe UI", 9),
        )
        title_label.pack(side="left")
        close_button = self._window_control_button(
            title_bar,
            "×",
            self._close_options,
            COLORS["danger"],
        )
        close_button.pack(side="right", fill="y")

        for widget in (title_bar, icon_label, title_label):
            widget.bind("<ButtonPress-1>", self._start_options_drag)
            widget.bind("<B1-Motion>", self._drag_options_window)

    def _start_options_drag(self, event: tk.Event) -> None:
        if self.options_window is None:
            return
        self.options_drag_offset = (
            event.x_root - self.options_window.winfo_x(),
            event.y_root - self.options_window.winfo_y(),
        )

    def _drag_options_window(self, event: tk.Event) -> None:
        if self.options_window is None:
            return
        x = event.x_root - self.options_drag_offset[0]
        y = event.y_root - self.options_drag_offset[1]
        self.options_window.geometry(f"+{x}+{y}")

    def _window_control_button(
        self,
        parent: tk.Widget,
        text: str,
        command,
        hover_color: str,
    ) -> tk.Button:
        button = tk.Button(
            parent,
            text=text,
            command=command,
            width=5,
            bg=COLORS["background"],
            fg=COLORS["text"],
            activebackground=hover_color,
            activeforeground=COLORS["text"],
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            font=("Segoe UI", 11),
            takefocus=False,
        )
        button.bind("<Enter>", lambda _event: button.configure(bg=hover_color))
        button.bind("<Leave>", lambda _event: button.configure(bg=COLORS["background"]))
        return button

    def _start_window_drag(self, event: tk.Event) -> None:
        if self._window_is_maximized():
            return
        self.window_drag_offset = (
            event.x_root - self.root.winfo_x(),
            event.y_root - self.root.winfo_y(),
        )

    def _drag_window(self, event: tk.Event) -> None:
        if self._window_is_maximized():
            return
        x = event.x_root - self.window_drag_offset[0]
        y = event.y_root - self.window_drag_offset[1]
        self.root.geometry(f"+{x}+{y}")

    def _window_is_maximized(self) -> bool:
        if os.name != "nt":
            return self.root.state() == "zoomed"
        try:
            user32 = ctypes.windll.user32
            user32.IsZoomed.argtypes = (wintypes.HWND,)
            user32.IsZoomed.restype = wintypes.BOOL
            return bool(user32.IsZoomed(_native_window_handle(self.root)))
        except (AttributeError, OSError, tk.TclError):
            return False

    def _show_window(self, command: int) -> None:
        if os.name != "nt":
            if command == 6:
                self.root.iconify()
            else:
                self.root.state("normal" if self.root.state() == "zoomed" else "zoomed")
            return
        try:
            user32 = ctypes.windll.user32
            user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
            user32.ShowWindow.restype = wintypes.BOOL
            user32.ShowWindow(_native_window_handle(self.root), command)
        except (AttributeError, OSError, tk.TclError):
            return

    def _minimize_window(self) -> None:
        self._show_window(6)  # SW_MINIMIZE

    def _toggle_window_maximized(self, _event: tk.Event | None = None) -> str:
        self._show_window(9 if self._window_is_maximized() else 3)  # SW_RESTORE / SW_MAXIMIZE
        self.root.after(50, self._sync_maximize_button)
        return "break"

    def _sync_maximize_button(self, _event: tk.Event | None = None) -> None:
        try:
            self.maximize_button.configure(text="❐" if self._window_is_maximized() else "□")
        except (AttributeError, tk.TclError):
            return

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(
            "KillEcho.TCombobox",
            fieldbackground=COLORS["surface_alt"],
            background=COLORS["surface"],
            foreground=COLORS["text"],
            arrowcolor=COLORS["lime"],
            bordercolor=COLORS["border_soft"],
            lightcolor=COLORS["border_soft"],
            darkcolor=COLORS["border_soft"],
            arrowsize=14,
            borderwidth=1,
            relief="flat",
            font=(self.display_font, 10),
            padding=7,
        )
        style.map(
            "KillEcho.TCombobox",
            fieldbackground=[("readonly", COLORS["surface_alt"])],
            foreground=[("readonly", COLORS["text"])],
            selectbackground=[("readonly", COLORS["surface_alt"])],
            selectforeground=[("readonly", COLORS["text"])],
            background=[("active", COLORS["surface_hover"]), ("readonly", COLORS["surface"])],
            arrowcolor=[("active", COLORS["lime_hover"]), ("readonly", COLORS["lime"])],
            bordercolor=[("focus", COLORS["purple"]), ("readonly", COLORS["border_soft"])],
            lightcolor=[("focus", COLORS["purple"]), ("readonly", COLORS["border_soft"])],
            darkcolor=[("focus", COLORS["purple"]), ("readonly", COLORS["border_soft"])],
        )
        style.configure(
            "KillEcho.Horizontal.TScale",
            background=COLORS["lime"],
            troughcolor="#0E0C11",
            bordercolor=COLORS["surface_alt"],
            lightcolor=COLORS["lime"],
            darkcolor=COLORS["lime_dark"],
            sliderlength=18,
            gripcount=0,
            borderwidth=0,
        )
        style.map(
            "KillEcho.Horizontal.TScale",
            background=[("active", COLORS["lime_hover"]), ("!active", COLORS["lime"])],
            lightcolor=[("active", COLORS["lime_hover"]), ("!active", COLORS["lime"])],
            darkcolor=[("active", COLORS["lime"]), ("!active", COLORS["lime_dark"])],
        )
        self.root.option_add("*TCombobox*Listbox.background", COLORS["surface_alt"])
        self.root.option_add("*TCombobox*Listbox.foreground", COLORS["text"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", COLORS["border"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", COLORS["text"])
        self.root.option_add("*TCombobox*Listbox.font", (self.display_font, 10))

    def _build_header(self) -> None:
        canvas = tk.Canvas(
            self.root,
            height=112,
            bg=COLORS["surface"],
            highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        canvas.pack(fill="x", padx=14, pady=(14, 10))
        for x in range(8, 940, 14):
            for y in range(8, 112, 14):
                canvas.create_oval(x, y, x + 2, y + 2, fill="#2A2031", outline="")
        canvas.create_polygon(680, 0, 940, 0, 860, 112, 600, 112, fill=COLORS["lime"], outline="")
        canvas.create_text(
            28,
            37,
            text="KILL",
            fill=COLORS["text"],
            font=(self.display_font, 34, "bold"),
            anchor="w",
        )
        canvas.create_text(
            118,
            37,
            text="ECHO",
            fill=COLORS["lime"],
            font=(self.display_font, 34, "bold"),
            anchor="w",
        )
        self.options_button = tk.Button(
            canvas,
            text=self.tr("header.options"),
            command=self._open_options,
            bg=COLORS["surface_alt"],
            fg=COLORS["lime"],
            activebackground=COLORS["border"],
            activeforeground=COLORS["text"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=COLORS["border_soft"],
            font=(self.display_font, 8, "bold"),
            cursor="hand2",
        )
        canvas.create_window(28, 80, window=self.options_button, width=94, height=25, anchor="w")
        canvas.create_text(
            850,
            42,
            text=f"v{__version__}",
            fill=COLORS["background"],
            font=("Bahnschrift", 13, "bold"),
            anchor="e",
        )
        canvas.create_text(
            850,
            72,
            text=self.tr("header.stop"),
            fill=COLORS["background"],
            font=("Bahnschrift", 9, "bold"),
            anchor="e",
            justify="right",
        )

    def _build_content(self) -> None:
        body = tk.Frame(self.root, bg=COLORS["background"])
        body.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self._build_hero_card(body)
        self._build_control_card(body)

    def _card(self, parent: tk.Widget) -> tk.Frame:
        return tk.Frame(
            parent,
            bg=COLORS["surface"],
            highlightthickness=1,
            highlightbackground=COLORS["border_soft"],
        )

    def _section_label(self, parent: tk.Widget, text: str) -> tk.Label:
        return tk.Label(
            parent,
            text=f"▌  {text.upper()}",
            bg=COLORS["surface"],
            fg=COLORS["lime"],
            font=(self.display_font, 10, "bold"),
            anchor="w",
        )

    def _build_hero_card(self, parent: tk.Widget) -> None:
        card = self._card(parent)
        card.grid(row=0, column=0, sticky="ns", padx=(0, 10))
        card.configure(width=278)
        card.grid_propagate(False)

        self._section_label(card, self.tr("source.title")).pack(fill="x", padx=16, pady=(16, 8))
        self.hero_var = tk.StringVar()
        self.hero_combo = ttk.Combobox(
            card,
            textvariable=self.hero_var,
            values=self.hero_names,
            state="normal",
            style="KillEcho.TCombobox",
            font=(self.display_font, 10),
            width=27,
        )
        self.hero_popdown_key_command = self.root.register(self._handle_hero_popdown_key)
        self.hero_combo.pack(fill="x", padx=16)
        self.hero_combo.bind("<<ComboboxSelected>>", self._accept_hero_selection)
        self.hero_combo.bind("<KeyRelease>", self._filter_hero_choices)
        self.hero_combo.bind("<Return>", self._commit_hero_search)
        self.hero_combo.bind("<Escape>", self._cancel_hero_search)
        self.hero_combo.bind("<FocusOut>", self._restore_previous_hero_if_invalid)
        self.hero_combo.bind("<Button-1>", self._prepare_hero_search, add="+")

        portrait_frame = tk.Frame(
            card,
            bg=COLORS["surface_alt"],
            height=242,
            highlightthickness=1,
            highlightbackground=COLORS["border_soft"],
        )
        portrait_frame.pack(fill="x", padx=16, pady=14)
        portrait_frame.pack_propagate(False)
        self.portrait_label = tk.Label(portrait_frame, bg=COLORS["surface_alt"], cursor="hand2")
        self.portrait_label.pack(fill="both", expand=True)
        self.portrait_label.bind("<ButtonRelease-1>", self._open_hero_selector)

        self.message_count_var = tk.StringVar(value=self.tr("source.messages.other", count=0))
        tk.Label(
            card,
            textvariable=self.message_count_var,
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Bahnschrift", 10),
        ).pack(pady=(0, 8))

        tk.Button(
            card,
            text=self.tr("source.open_file"),
            command=self._open_message_file,
            bg=COLORS["surface_alt"],
            fg=COLORS["text"],
            activebackground=COLORS["border"],
            activeforeground=COLORS["text"],
            relief="flat",
            font=("Bahnschrift", 9, "bold"),
            cursor="hand2",
        ).pack(fill="x", padx=16, pady=(0, 12), ipady=7)

    def _build_control_card(self, parent: tk.Widget) -> None:
        card = self._card(parent)
        card.grid(row=0, column=1, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(4, weight=1)

        status_row = tk.Frame(
            card,
            bg=COLORS["surface_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["border_soft"],
        )
        status_row.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 8))
        status_row.grid_columnconfigure(1, weight=1)
        self.status_dot = tk.Label(
            status_row, text="●", bg=COLORS["surface_alt"], fg=COLORS["muted"], font=("Arial", 18)
        )
        self.status_dot.grid(row=0, column=0, padx=(12, 8), pady=8)
        self.status_var = tk.StringVar(value=self.tr("status.standby"))
        tk.Label(
            status_row,
            textvariable=self.status_var,
            bg=COLORS["surface_alt"],
            fg=COLORS["text"],
            font=(self.display_font, 16, "bold"),
            anchor="w",
        ).grid(row=0, column=1, sticky="w")

        settings = tk.Frame(card, bg=COLORS["surface"])
        settings.grid(row=1, column=0, sticky="ew", padx=16)
        settings.grid_columnconfigure(0, weight=1)
        self._build_detection_settings(settings)

        button_row = tk.Frame(card, bg=COLORS["surface"])
        button_row.grid(row=2, column=0, sticky="ew", padx=16, pady=12)
        button_row.grid_columnconfigure(0, weight=1)
        button_row.grid_columnconfigure(1, weight=1)
        button_row.grid_columnconfigure(2, weight=1)
        self.start_button = self._action_button(
            button_row,
            self.tr("action.start"),
            self._start,
            COLORS["lime"],
            COLORS["start_button_text"],
        )
        self.start_button.grid(row=0, column=0, sticky="ew", padx=(0, 6), ipady=8)
        self.stop_button = self._action_button(
            button_row,
            self.tr("action.stop"),
            self._stop,
            COLORS["danger"],
            COLORS["start_button_text"],
        )
        self.stop_button.grid(row=0, column=1, sticky="ew", padx=3, ipady=8)
        self.test_button = self._action_button(
            button_row, self.tr("action.test"), self._test_scan, COLORS["surface_alt"], COLORS["text"]
        )
        self.test_button.grid(row=0, column=2, sticky="ew", padx=(6, 0), ipady=8)
        self.start_indicator = tk.Frame(button_row, height=4, bg=COLORS["border_soft"])
        self.start_indicator.grid(row=1, column=0, sticky="ew", padx=(0, 6), pady=(4, 0))
        self.stop_indicator = tk.Frame(button_row, height=4, bg=COLORS["border_soft"])
        self.stop_indicator.grid(row=1, column=1, sticky="ew", padx=3, pady=(4, 0))
        self.test_indicator = tk.Frame(button_row, height=4, bg=COLORS["border_soft"])
        self.test_indicator.grid(row=1, column=2, sticky="ew", padx=(6, 0), pady=(4, 0))

        self._section_label(card, self.tr("feed.title")).grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 6))
        self.event_log = tk.Text(
            card,
            height=8,
            bg="#0E0C11",
            fg=COLORS["muted"],
            insertbackground=COLORS["text"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=COLORS["border_soft"],
            font=("Cascadia Mono", 8),
            state="disabled",
            wrap="word",
        )
        self.event_log.grid(row=4, column=0, sticky="nsew", padx=16, pady=(0, 8))

        tk.Label(
            card,
            text=self.tr("legal.disclaimer"),
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=(self.display_font, 9),
        ).grid(row=5, column=0, sticky="w", padx=16, pady=(0, 10))

    def _build_detection_settings(self, parent: tk.Widget) -> None:
        frame = tk.Frame(
            parent,
            bg=COLORS["surface_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["border_soft"],
        )
        frame.grid(row=0, column=0, sticky="nsew")
        self._setting_title(frame, self.tr("detection.title")).grid(
            row=0, column=0, columnspan=4, sticky="w", padx=10, pady=(9, 5)
        )

        self.full_screen_var = tk.BooleanVar(value=False)
        self._styled_checkbox(
            frame,
            self.tr("detection.full_screen"),
            self.full_screen_var,
            self._on_region_mode_changed,
        ).grid(row=1, column=0, columnspan=4, sticky="ew", padx=8)

        self.region_vars = {name: tk.StringVar() for name in ("X", "Y", "W", "H")}
        self.region_entries: list[tk.Entry] = []
        for index, name in enumerate(("X", "Y", "W", "H")):
            tk.Label(
                frame,
                text=name,
                bg=COLORS["surface_alt"],
                fg=COLORS["muted"],
                font=(self.display_font, 9),
            ).grid(
                row=2, column=index, pady=(5, 0)
            )
            entry = self._entry(frame, self.region_vars[name], width=5, numeric_only=True)
            entry.grid(row=3, column=index, padx=3, pady=(0, 8), sticky="ew")
            entry.bind("<FocusIn>", self._schedule_region_overlay)
            entry.bind("<KeyRelease>", self._schedule_region_overlay)
            self.region_entries.append(entry)
            frame.grid_columnconfigure(index, weight=1)

        tk.Button(
            frame,
            text=self.tr("detection.show_area"),
            command=self._show_region_overlay,
            bg=COLORS["surface"],
            fg=COLORS["lime"],
            activebackground=COLORS["border"],
            activeforeground=COLORS["text"],
            relief="flat",
            font=(self.display_font, 8, "bold"),
            cursor="hand2",
        ).grid(row=4, column=0, columnspan=4, sticky="ew", padx=8, pady=(0, 7), ipady=2)

    def _open_options(self) -> None:
        if self.options_window is not None:
            try:
                self.options_window.lift()
                self.options_window.focus_force()
                return
            except tk.TclError:
                self.options_window = None

        window = tk.Toplevel(self.root)
        self.options_window = window
        window.title(self.tr("options.window_title"))
        self._apply_window_icon(window)
        window.geometry("440x590")
        window.resizable(False, False)
        window.configure(bg=COLORS["background"])
        window.transient(self.root)
        window.protocol("WM_DELETE_WINDOW", self._close_options)
        window.bind("<Escape>", lambda _event: self._close_options())
        if self.custom_window_frame:
            schedule_frameless_window_style(window, show_in_taskbar=False)
            self._build_options_title_bar(window)
        else:
            schedule_window_chrome(window)

        panel = self._card(window)
        panel.pack(fill="both", expand=True, padx=14, pady=14)

        tk.Label(
            panel,
            text=self.tr("options.title"),
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=(self.display_font, 18, "bold"),
            anchor="w",
        ).pack(fill="x", padx=16, pady=(14, 2))
        tk.Label(
            panel,
            text=self.tr("options.subtitle"),
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=(self.display_font, 9),
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 12))

        temporary = {
            "cooldown": tk.StringVar(value=self.cooldown_var.get()),
            "poll": tk.StringVar(value=self.poll_var.get()),
            "template_height": tk.StringVar(value=self.template_height_var.get()),
            "chat_hotkey": tk.StringVar(value=self.chat_hotkey_var.get()),
            "confidence": tk.DoubleVar(value=self.confidence_var.get()),
        }
        order = tk.StringVar(value=self.message_order_var.get())

        event_frame = tk.Frame(
            panel,
            bg=COLORS["surface_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["border_soft"],
        )
        event_frame.pack(fill="x", padx=16)
        event_frame.grid_columnconfigure(1, weight=1)
        self._setting_title(event_frame, self.tr("options.event_control")).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=10, pady=(9, 5)
        )
        rows = [
            (self.tr("options.cooldown"), temporary["cooldown"], True),
            (self.tr("options.scan_every"), temporary["poll"], True),
            (self.tr("options.template_height"), temporary["template_height"], True),
            (self.tr("options.chat_hotkey"), temporary["chat_hotkey"], False),
        ]
        for row, (label, variable, monospace) in enumerate(rows, start=1):
            tk.Label(
                event_frame,
                text=label,
                bg=COLORS["surface_alt"],
                fg=COLORS["muted"],
                font=(self.display_font, 9),
            ).grid(row=row, column=0, sticky="w", padx=8, pady=3)
            self._entry(
                event_frame,
                variable,
                width=18,
                monospace=monospace,
            ).grid(row=row, column=1, sticky="ew", padx=(8, 8), pady=3)

        confidence_frame = tk.Frame(
            panel,
            bg=COLORS["surface_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["border_soft"],
        )
        confidence_frame.pack(fill="x", padx=16, pady=(10, 0))
        self._setting_title(confidence_frame, self.tr("options.confidence")).pack(fill="x", padx=10, pady=(9, 4))
        confidence_row = tk.Frame(confidence_frame, bg=COLORS["surface_alt"])
        confidence_row.pack(fill="x", padx=8, pady=(0, 8))
        confidence_row.grid_columnconfigure(0, weight=1)
        confidence_label = tk.Label(
            confidence_row,
            text=f"{temporary['confidence'].get():.2f}",
            bg=COLORS["surface_alt"],
            fg=COLORS["lime"],
            font=("Cascadia Mono", 9, "bold"),
            width=4,
        )
        confidence_scale = ttk.Scale(
            confidence_row,
            from_=0.50,
            to=0.99,
            variable=temporary["confidence"],
            style="KillEcho.Horizontal.TScale",
            command=lambda _value: confidence_label.configure(text=f"{temporary['confidence'].get():.2f}"),
        )
        confidence_scale.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        confidence_label.grid(row=0, column=1)

        order_frame = tk.Frame(
            panel,
            bg=COLORS["surface_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["border_soft"],
        )
        order_frame.pack(fill="x", padx=16, pady=(10, 0))
        self._setting_title(order_frame, self.tr("options.message_order")).pack(fill="x", padx=10, pady=(9, 4))
        for label, value in (
            (self.tr("options.random"), "random"),
            (self.tr("options.sequential"), "sequential"),
        ):
            self._styled_radio_option(
                order_frame,
                label,
                order,
                value,
            ).pack(fill="x", padx=8, pady=(0, 5))

        buttons = tk.Frame(panel, bg=COLORS["surface"])
        buttons.pack(fill="x", padx=16, pady=12)
        buttons.grid_columnconfigure(0, weight=1, uniform="options_actions")
        buttons.grid_columnconfigure(1, weight=1, uniform="options_actions")
        tk.Button(
            buttons,
            text=self.tr("options.cancel"),
            command=self._close_options,
            bg=COLORS["surface_alt"],
            fg=COLORS["text"],
            activebackground=COLORS["border"],
            activeforeground=COLORS["text"],
            relief="flat",
            font=(self.display_font, 9, "bold"),
            anchor="center",
            justify="center",
            cursor="hand2",
        ).grid(row=0, column=0, sticky="ew", padx=(0, 5), ipady=6)
        tk.Button(
            buttons,
            text=self.tr("options.save"),
            command=lambda: self._save_options(window, temporary, order),
            bg=COLORS["lime"],
            fg=COLORS["background"],
            activebackground=COLORS["lime_dark"],
            activeforeground=COLORS["background"],
            relief="flat",
            font=(self.display_font, 9, "bold"),
            anchor="center",
            justify="center",
            cursor="hand2",
        ).grid(row=0, column=1, sticky="ew", padx=(5, 0), ipady=6)

        window.update_idletasks()
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - window.winfo_width()) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - window.winfo_height()) // 2)
        window.geometry(f"+{x}+{y}")
        window.grab_set()
        window.focus_force()

    def _save_options(
        self,
        window: tk.Toplevel,
        temporary: dict[str, tk.Variable],
        order: tk.StringVar,
    ) -> None:
        previous = (
            self.cooldown_var.get(),
            self.poll_var.get(),
            self.template_height_var.get(),
            self.chat_hotkey_var.get(),
            self.message_order_var.get(),
            self.confidence_var.get(),
        )
        self.cooldown_var.set(temporary["cooldown"].get())
        self.poll_var.set(temporary["poll"].get())
        self.template_height_var.set(temporary["template_height"].get())
        self.chat_hotkey_var.set(temporary["chat_hotkey"].get())
        self.message_order_var.set(order.get())
        self.confidence_var.set(temporary["confidence"].get())
        try:
            config = self._collect_config()
            save_config(config)
        except Exception as error:
            self.cooldown_var.set(previous[0])
            self.poll_var.set(previous[1])
            self.template_height_var.set(previous[2])
            self.chat_hotkey_var.set(previous[3])
            self.message_order_var.set(previous[4])
            self.confidence_var.set(previous[5])
            messagebox.showerror("KillEcho", str(error), parent=window)
            return
        self.config = config
        self._log_event(self.tr("log.options_saved", order=config.message_order))
        self._close_options()

    def _close_options(self) -> None:
        if self.options_window is not None:
            try:
                self.options_window.grab_release()
                self.options_window.destroy()
            except tk.TclError:
                pass
            self.options_window = None

    def _setting_title(self, parent: tk.Widget, text: str) -> tk.Label:
        return tk.Label(
            parent,
            text=f"▌  {text}",
            bg=COLORS["surface_alt"],
            fg=COLORS["lime"],
            font=(self.display_font, 9, "bold"),
        )

    def _styled_radio_option(
        self,
        parent: tk.Widget,
        text: str,
        variable: tk.StringVar,
        value: str,
    ) -> tk.Frame:
        row = tk.Frame(
            parent,
            bg=COLORS["surface"],
            highlightthickness=1,
            highlightbackground=COLORS["border_soft"],
            cursor="hand2",
        )
        indicator = tk.Label(
            row,
            text="○",
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Arial", 12, "bold"),
            width=2,
            cursor="hand2",
        )
        indicator.pack(side="left", padx=(8, 2), pady=6)
        label = tk.Label(
            row,
            text=text,
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=(self.display_font, 10),
            anchor="w",
            cursor="hand2",
        )
        label.pack(side="left", fill="x", expand=True, padx=(0, 8), pady=6)

        def refresh(*_args) -> None:
            selected = variable.get() == value
            background = COLORS["surface_hover"] if selected else COLORS["surface"]
            row.configure(
                bg=background,
                highlightbackground=COLORS["lime"] if selected else COLORS["border_soft"],
            )
            indicator.configure(
                text="●" if selected else "○",
                bg=background,
                fg=COLORS["lime"] if selected else COLORS["muted"],
            )
            label.configure(bg=background)

        def select(_event=None) -> None:
            variable.set(value)

        def enter(_event=None) -> None:
            row.configure(bg=COLORS["surface_hover"])
            indicator.configure(bg=COLORS["surface_hover"])
            label.configure(bg=COLORS["surface_hover"])

        for widget in (row, indicator, label):
            widget.bind("<Button-1>", select)
            widget.bind("<Enter>", enter)
            widget.bind("<Leave>", refresh)
        variable.trace_add("write", refresh)
        refresh()
        return row

    def _styled_checkbox(
        self,
        parent: tk.Widget,
        text: str,
        variable: tk.BooleanVar,
        command,
    ) -> tk.Frame:
        row = tk.Frame(
            parent,
            bg=COLORS["surface"],
            highlightthickness=1,
            highlightbackground=COLORS["border_soft"],
            cursor="hand2",
        )
        indicator = tk.Label(
            row,
            text="",
            bg=COLORS["background"],
            fg=COLORS["background"],
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            font=("Arial", 9, "bold"),
            width=2,
            cursor="hand2",
        )
        indicator.pack(side="left", padx=(8, 5), pady=5)
        label = tk.Label(
            row,
            text=text,
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=(self.display_font, 9),
            anchor="w",
            cursor="hand2",
        )
        label.pack(side="left", fill="x", expand=True, padx=(0, 8), pady=5)

        def refresh(*_args) -> None:
            selected = variable.get()
            indicator.configure(
                text="✓" if selected else "",
                bg=COLORS["lime"] if selected else COLORS["background"],
                highlightbackground=COLORS["lime"] if selected else COLORS["border"],
            )

        def toggle(_event=None) -> None:
            variable.set(not variable.get())
            command()

        for widget in (row, indicator, label):
            widget.bind("<Button-1>", toggle)
        variable.trace_add("write", refresh)
        refresh()
        return row

    def _entry(
        self,
        parent: tk.Widget,
        variable: tk.StringVar,
        width: int,
        numeric_only: bool = False,
        monospace: bool = False,
    ) -> tk.Entry:
        options = {}
        if numeric_only:
            options = {"validate": "key", "validatecommand": self.numeric_validation}
        return tk.Entry(
            parent,
            textvariable=variable,
            width=width,
            bg="#0E0C11",
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            insertwidth=2,
            selectbackground=COLORS["purple"],
            selectforeground=COLORS["text"],
            disabledbackground="#242027",
            disabledforeground=COLORS["muted"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=COLORS["border_soft"],
            highlightcolor=COLORS["purple"],
            font=("Cascadia Mono", 9) if numeric_only or monospace else (self.display_font, 10),
            exportselection=False,
            **options,
        )

    def _action_button(self, parent: tk.Widget, text: str, command, background: str, foreground: str) -> tk.Button:
        hover_background = {
            COLORS["lime"]: COLORS["lime_hover"],
            COLORS["danger"]: COLORS["danger_hover"],
            COLORS["surface_alt"]: COLORS["surface_hover"],
        }.get(background, background)
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=background,
            fg=foreground,
            activebackground=hover_background,
            activeforeground=foreground,
            disabledforeground=COLORS["disabled_button_text"],
            relief="flat",
            borderwidth=0,
            highlightthickness=2,
            highlightbackground="#3A3040",
            highlightcolor="#3A3040",
            font=(self.display_font, 10, "bold"),
            cursor="hand2",
        )

    def _load_config_into_form(self) -> None:
        selected = next((hero for hero in self.heroes if hero.slug == self.config.hero_slug), self.heroes[0])
        self.hero_var.set(selected.display_name)
        self.full_screen_var.set(self.config.use_full_screen)
        values = {
            "X": self.config.region.x,
            "Y": self.config.region.y,
            "W": self.config.region.width,
            "H": self.config.region.height,
        }
        for name, value in values.items():
            self.region_vars[name].set(str(value))
        self.confidence_var.set(self.config.confidence)
        self.cooldown_var.set(str(self.config.cooldown_seconds))
        self.poll_var.set(str(self.config.poll_interval_seconds))
        self.template_height_var.set(str(self.config.template_height))
        self.chat_hotkey_var.set(self.config.chat_hotkey)
        self.message_order_var.set(self.config.message_order)
        self._toggle_region_entries()
        self._show_selected_hero()

    def _collect_config(self) -> AppConfig:
        hero = self._selected_hero()
        config = AppConfig(
            hero_slug=hero.slug,
            use_full_screen=self.full_screen_var.get(),
            region=ScreenRegion(
                int(self.region_vars["X"].get()),
                int(self.region_vars["Y"].get()),
                int(self.region_vars["W"].get()),
                int(self.region_vars["H"].get()),
            ),
            confidence=float(self.confidence_var.get()),
            template_height=int(self.template_height_var.get()),
            scale_min=self.config.scale_min,
            scale_max=self.config.scale_max,
            scale_step=self.config.scale_step,
            cooldown_seconds=float(self.cooldown_var.get()),
            poll_interval_seconds=float(self.poll_var.get()),
            clear_frames=self.config.clear_frames,
            chat_hotkey=self.chat_hotkey_var.get().strip(),
            emergency_hotkey=self.config.emergency_hotkey,
            max_message_length=self.config.max_message_length,
            message_order=self.message_order_var.get(),
        )
        config.validate()
        return config

    def _selected_hero(self) -> Hero:
        value = self.hero_var.get().strip()
        hero = self.hero_by_display.get(value)
        if hero is None:
            matches = self._matching_hero_names(value)
            if len(matches) == 1:
                self.hero_var.set(matches[0])
                hero = self.hero_by_display[matches[0]]
        if hero is None and self.last_selected_hero:
            self.hero_var.set(self.last_selected_hero)
            self.hero_combo.configure(values=self.hero_names)
            hero = self.hero_by_display.get(self.last_selected_hero)
        if hero is None:
            raise ValueError(self.tr("error.select_hero"))
        return hero

    def _matching_hero_names(self, query: str) -> tuple[str, ...]:
        normalized = query.strip().casefold()
        if not normalized:
            return self.hero_names
        return tuple(name for name in self.hero_names if normalized in name.casefold())

    def _post_hero_choices(self) -> None:
        if "disabled" in self.hero_combo.state():
            return
        if self._hero_popdown_is_open():
            self._bind_hero_popdown_keys()
            return
        try:
            self.root.tk.call("ttk::combobox::Post", str(self.hero_combo))
            self._bind_hero_popdown_keys()
        except tk.TclError:
            self.hero_combo.event_generate("<Down>")

    def _hero_popdown_is_open(self) -> bool:
        try:
            popdown = self.root.tk.call("ttk::combobox::PopdownWindow", str(self.hero_combo))
            return bool(int(self.root.tk.call("winfo", "ismapped", popdown)))
        except tk.TclError:
            return False

    def _bind_hero_popdown_keys(self) -> None:
        try:
            popdown = self.root.tk.call("ttk::combobox::PopdownWindow", str(self.hero_combo))
            listbox = f"{popdown}.f.l"
            script = f'if {{"[{self.hero_popdown_key_command} %A %K %s]" == "break"}} break'
            self.root.tk.call("bind", listbox, "<KeyPress>", script)
        except tk.TclError:
            pass

    def _handle_hero_popdown_key(self, character: str, keysym: str, state: str) -> str:
        modifier_state = int(state)
        if keysym == "BackSpace":
            self.hero_search_query = self.hero_search_query[:-1]
        elif keysym == "Delete":
            self.hero_search_query = ""
        elif character and character.isprintable() and not modifier_state & 0xC:
            self.hero_search_query += character
        else:
            return ""

        self.hero_var.set(self.hero_search_query)
        self.hero_combo.icursor("end")
        self._set_hero_search_results(self.hero_search_query)
        return "break"

    def _set_hero_search_results(self, query: str) -> None:
        matches = self._matching_hero_names(query)
        self.hero_combo.configure(values=matches or ("",))

    def _prepare_hero_search(self, _event: tk.Event | None = None) -> None:
        self.hero_search_query = ""
        self.hero_combo.configure(values=self.hero_names)
        self.root.after_idle(self._focus_hero_search_entry)

    def _focus_hero_search_entry(self) -> None:
        self.hero_combo.selection_range(0, "end")
        self._bind_hero_popdown_keys()

    def _open_hero_selector(self, _event: tk.Event | None = None) -> str:
        if "disabled" in self.hero_combo.state():
            return "break"
        self.hero_search_query = ""
        self.hero_combo.configure(values=self.hero_names)
        self.hero_combo.focus_set()
        self.hero_combo.selection_range(0, "end")
        self.root.after_idle(self._post_hero_choices)
        return "break"

    def _filter_hero_choices(self, event: tk.Event) -> None:
        if event.keysym in {
            "Alt_L",
            "Alt_R",
            "Control_L",
            "Control_R",
            "Down",
            "End",
            "Escape",
            "Home",
            "Left",
            "Return",
            "Right",
            "Shift_L",
            "Shift_R",
            "Tab",
            "Up",
        }:
            return
        self.hero_search_query = self.hero_var.get()
        self._set_hero_search_results(self.hero_search_query)
        self.root.after_idle(self._post_hero_choices)

    def _accept_hero_selection(self, _event: tk.Event | None = None) -> None:
        self.hero_combo.configure(values=self.hero_names)
        self._show_selected_hero()

    def _commit_hero_search(self, _event: tk.Event | None = None) -> str:
        matches = self._matching_hero_names(self.hero_var.get())
        if not matches:
            self.root.bell()
            return "break"
        self.hero_var.set(matches[0])
        self.hero_combo.configure(values=self.hero_names)
        self._show_selected_hero()
        self.hero_combo.selection_clear()
        return "break"

    def _cancel_hero_search(self, _event: tk.Event | None = None) -> str:
        if self.last_selected_hero:
            self.hero_var.set(self.last_selected_hero)
        self.hero_combo.configure(values=self.hero_names)
        try:
            self.root.tk.call("ttk::combobox::Unpost", str(self.hero_combo))
        except tk.TclError:
            pass
        self.hero_combo.selection_clear()
        return "break"

    def _restore_previous_hero_if_invalid(self, event: tk.Event | None = None) -> None:
        if event is not None:
            self.root.after_idle(self._restore_previous_hero_if_invalid)
            return
        if self._hero_popdown_is_open():
            return
        if self.hero_var.get().strip() in self.hero_by_display:
            return
        if self.last_selected_hero:
            self.hero_var.set(self.last_selected_hero)
        self.hero_combo.configure(values=self.hero_names)
        self.hero_combo.selection_clear()

    def _show_selected_hero(self) -> None:
        try:
            hero = self._selected_hero()
            with Image.open(hero.image_path) as source:
                image = source.convert("RGBA")
                image.thumbnail((210, 210), Image.Resampling.LANCZOS)
                background = Image.new("RGBA", image.size, COLORS["surface_alt"])
                background.alpha_composite(image)
                self.portrait_image = ImageTk.PhotoImage(background.convert("RGB"))
            self.portrait_label.configure(image=self.portrait_image)
            self.last_selected_hero = hero.display_name
            pool = MessagePool(hero.text_path, self.config.max_message_length, order=self.message_order_var.get())
            count = len(pool.messages)
            key = "source.messages.one" if count == 1 else "source.messages.other"
            self.message_count_var.set(self.tr(key, count=count))
        except Exception as error:
            self.portrait_label.configure(image="", text=self.tr("source.asset_error"), fg=COLORS["danger"])
            self.message_count_var.set(str(error))

    def _toggle_region_entries(self) -> None:
        state = "disabled" if self.full_screen_var.get() else "normal"
        for entry in self.region_entries:
            entry.configure(state=state)

    def _on_region_mode_changed(self) -> None:
        self._toggle_region_entries()
        self._schedule_region_overlay()

    def _schedule_region_overlay(self, _event=None) -> None:
        if self.region_overlay_after is not None:
            try:
                self.root.after_cancel(self.region_overlay_after)
            except tk.TclError:
                pass
        self.region_overlay_after = self.root.after(220, self._show_region_overlay)

    def _overlay_region(self) -> ScreenRegion | None:
        if self.full_screen_var.get():
            return ScreenRegion(0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        try:
            region = ScreenRegion(
                int(self.region_vars["X"].get()),
                int(self.region_vars["Y"].get()),
                int(self.region_vars["W"].get()),
                int(self.region_vars["H"].get()),
            )
            region.validate()
            return region
        except ValueError:
            return None

    def _show_region_overlay(self) -> None:
        self.region_overlay_after = None
        region = self._overlay_region()
        if region is None:
            return
        self._hide_region_overlay()

        transparent = "#010203"
        window = tk.Toplevel(self.root)
        self.region_overlay = window
        window.overrideredirect(True)
        window.configure(bg=transparent)
        window.geometry(f"{region.width}x{region.height}+{region.x}+{region.y}")
        window.attributes("-topmost", True)
        try:
            window.attributes("-transparentcolor", transparent)
            window.attributes("-disabled", True)
        except tk.TclError:
            window.attributes("-alpha", 0.28)

        canvas = tk.Canvas(window, bg=transparent, highlightthickness=0, borderwidth=0)
        canvas.pack(fill="both", expand=True)
        canvas.create_rectangle(3, 3, region.width - 4, region.height - 4, outline=COLORS["lime"], width=5)
        label_font = tkfont.Font(family=self.display_font, size=9, weight="bold")
        full_label = self.tr(
            "detection.overlay.full",
            x=region.x,
            y=region.y,
            width=region.width,
            height=region.height,
        )
        label_text = select_overlay_label(
            full_label,
            max(0, region.width - 34),
            label_font.measure,
            self.tr("detection.overlay.medium"),
            self.tr("detection.overlay.short"),
        )
        if label_text is not None:
            label_right = min(region.width - 8, 27 + label_font.measure(label_text))
            canvas.create_rectangle(8, 8, label_right, 38, fill=COLORS["background"], outline=COLORS["lime"], width=1)
            canvas.create_text(
                17,
                23,
                text=label_text,
                fill=COLORS["text"],
                font=label_font,
                anchor="w",
            )
        window.after(2200, self._hide_region_overlay)

    def _hide_region_overlay(self) -> None:
        if self.region_overlay is not None:
            try:
                self.region_overlay.destroy()
            except tk.TclError:
                pass
            self.region_overlay = None

    def _open_message_file(self) -> None:
        try:
            os.startfile(self._selected_hero().text_path)
        except Exception as error:
            messagebox.showerror("KillEcho", str(error), parent=self.root)

    def _build_matcher(self, config: AppConfig, hero: Hero) -> ScreenMatcher:
        region = None if config.use_full_screen else config.region
        return ScreenMatcher(
            image_path=hero.image_path,
            template_height=config.template_height,
            confidence=config.confidence,
            scale_min=config.scale_min,
            scale_max=config.scale_max,
            scale_step=config.scale_step,
            region=region,
        )

    def _start(self) -> None:
        try:
            self.stopping = False
            config = self._collect_config()
            hero = self._selected_hero()
            message_pool = MessagePool(hero.text_path, config.max_message_length, order=config.message_order)
            matcher = self._build_matcher(config, hero)
            save_config(config)
            self.config = config
            self.monitor = KillMonitor(
                matcher=matcher,
                message_pool=message_pool,
                sender=ChatSender(config.chat_hotkey),
                poll_interval=config.poll_interval_seconds,
                cooldown_seconds=config.cooldown_seconds,
                clear_frames=config.clear_frames,
                emergency_hotkey=config.emergency_hotkey,
                on_scan=lambda result: self._post(self._on_scan, result),
                on_message=lambda message: self._post(self._on_message, message),
                on_error=lambda error: self._post(self._on_error, error),
                on_stopped=lambda: self._post(self._on_stopped),
                logger=self.logger,
            )
            self._set_running(True)
            if config.use_full_screen:
                message = self.tr("log.monitoring.full_screen", hero=hero.display_name)
            else:
                message = self.tr(
                    "log.monitoring.region",
                    hero=hero.display_name,
                    x=config.region.x,
                    y=config.region.y,
                    width=config.region.width,
                    height=config.region.height,
                )
            self._log_event(message)
            self.monitor.start()
        except Exception as error:
            messagebox.showerror("KillEcho", str(error), parent=self.root)

    def _stop(self) -> None:
        if self.monitor:
            self.stopping = True
            self.monitor.request_stop()
            self.status_var.set(self.tr("status.stopping"))
            self._update_action_borders()
            self._log_event(self.tr("log.stop_requested"))

    def _test_scan(self) -> None:
        self._activate_test_button()
        try:
            config = self._collect_config()
            hero = self._selected_hero()
            matcher = self._build_matcher(config, hero)
            self.test_scan_in_progress = True
            self.status_var.set(self.tr("status.testing"))
            self.status_dot.configure(fg=COLORS["lime"])
            self._log_event(self.tr("log.calibration_started"))

            def scan() -> None:
                try:
                    result = matcher.scan()
                    self._post(self._finish_test_scan, result, None)
                except Exception as error:
                    self._post(self._finish_test_scan, None, error)

            threading.Thread(target=scan, name="KillEchoTestScan", daemon=True).start()
        except Exception as error:
            messagebox.showerror("KillEcho", str(error), parent=self.root)

    def _finish_test_scan(self, result: MatchResult | None, error: Exception | None) -> None:
        self.test_scan_in_progress = False
        self.test_button.configure(
            state="normal" if self.monitor is None and not self.test_button_active else "disabled"
        )
        self.status_var.set(self.tr("status.scanning") if self.monitor is not None else self.tr("status.standby"))
        self.status_dot.configure(fg=COLORS["purple"] if self.monitor is not None else COLORS["muted"])
        self._update_action_borders()
        if error:
            self._log_event(self.tr("log.calibration_failed", error=error))
            messagebox.showerror("KillEcho", str(error), parent=self.root)
            return
        assert result is not None
        state = self.tr("log.match") if result.detected else self.tr("log.no_match")
        self._log_event(self.tr("log.calibration_result", state=state, score=result.score))

    def _activate_test_button(self) -> None:
        if self.test_button_after is not None:
            try:
                self.root.after_cancel(self.test_button_after)
            except tk.TclError:
                pass
        self.test_button_active = True
        self.test_button.configure(state="disabled")
        self._update_action_borders()
        self.test_button_after = self.root.after(TEST_BUTTON_ACTIVE_MS, self._deactivate_test_button)

    def _deactivate_test_button(self) -> None:
        self.test_button_after = None
        self.test_button_active = False
        if self.monitor is None and not self.test_scan_in_progress:
            self.test_button.configure(state="normal")
        self._update_action_borders()

    def _on_scan(self, result: MatchResult) -> None:
        self.status_dot.configure(fg=COLORS["lime"] if result.detected else COLORS["purple"])
        self.status_var.set(self.tr("status.target_locked") if result.detected else self.tr("status.scanning"))

    def _on_message(self, _message: str) -> None:
        self.status_var.set(self.tr("status.echo_sent"))
        self.status_dot.configure(fg=COLORS["lime"])
        self._log_event(self.tr("log.message_sent"))

    def _on_error(self, error: Exception) -> None:
        self._log_event(self.tr("log.monitor_error", error=error))
        messagebox.showerror("KillEcho", str(error), parent=self.root)

    def _on_stopped(self) -> None:
        self.monitor = None
        self.stopping = False
        self._set_running(False)
        self._log_event(self.tr("log.monitoring_stopped"))

    def _set_running(self, running: bool) -> None:
        if not running:
            self.stopping = False
        self.start_button.configure(state="disabled" if running else "normal")
        self.stop_button.configure(state="normal" if running else "disabled")
        test_disabled = running or self.test_scan_in_progress or self.test_button_active
        self.test_button.configure(state="disabled" if test_disabled else "normal")
        self.hero_combo.configure(state="disabled" if running else "normal")
        self.options_button.configure(state="disabled" if running else "normal")
        self.status_var.set(self.tr("status.scanning") if running else self.tr("status.standby"))
        self.status_dot.configure(fg=COLORS["purple"] if running else COLORS["muted"])
        self._update_action_borders()

    @staticmethod
    def _set_button_border(button: tk.Button, color: str) -> None:
        button.configure(highlightbackground=color, highlightcolor=color)

    def _update_action_borders(self) -> None:
        neutral = COLORS["border_soft"]
        start_selected = self.monitor is not None and not self.stopping
        stop_selected = self.stopping
        start_color = COLORS["lime"] if start_selected else neutral
        stop_color = COLORS["danger"] if stop_selected else neutral
        test_color = COLORS["purple"] if self.test_button_active else neutral
        self._set_button_border(self.start_button, start_color)
        self._set_button_border(self.stop_button, stop_color)
        self._set_button_border(self.test_button, test_color)
        self.start_button.configure(
            fg=COLORS["selected_button_text"] if start_selected else COLORS["start_button_text"],
            activeforeground=COLORS["selected_button_text"] if start_selected else COLORS["start_button_text"],
            disabledforeground=(
                COLORS["selected_button_text"] if start_selected else COLORS["disabled_button_text"]
            ),
        )
        self.stop_button.configure(
            fg=COLORS["selected_button_text"] if stop_selected else COLORS["start_button_text"],
            activeforeground=COLORS["selected_button_text"] if stop_selected else COLORS["start_button_text"],
            disabledforeground=(
                COLORS["selected_button_text"] if stop_selected else COLORS["start_button_text"]
            ),
        )
        self.start_indicator.configure(bg=start_color)
        self.stop_indicator.configure(bg=stop_color)
        self.test_indicator.configure(bg=test_color)

    def _post(self, callback, *args) -> None:
        try:
            self.root.after(0, callback, *args)
        except tk.TclError:
            pass

    def _log_event(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.event_log.configure(state="normal")
        self.event_log.insert("end", f"[{timestamp}] {message}\n")
        line_count = int(self.event_log.index("end-1c").split(".", maxsplit=1)[0])
        if line_count > MAX_EVENT_LOG_LINES:
            self.event_log.delete("1.0", f"{line_count - MAX_EVENT_LOG_LINES + 1}.0")
        self.event_log.see("end")
        self.event_log.configure(state="disabled")

    def _close(self) -> None:
        self._hide_region_overlay()
        self._close_options()
        if self.monitor:
            self.monitor.request_stop()
        try:
            save_config(self._collect_config())
        except (ValueError, OSError):
            pass
        self.root.destroy()


def run_app() -> None:
    pyautogui.FAILSAFE = True
    set_windows_app_identity()
    root = tk.Tk()
    KillEchoApp(root)
    root.mainloop()
