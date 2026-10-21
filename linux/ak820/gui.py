"""Tkinter desktop UI for the AJAZZ AK820."""

from __future__ import annotations

import contextlib
import json
import pathlib
import queue
import threading
import time
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk

from . import backends, evision, hidraw, screen, theme
from .effects import EFFECTS, effect_leds
from .protocol import BLACK, RGB
from .resources import icon_path, layout_path, udev_rule_path

PALETTE = [
    "#ff2d55",
    "#ff7a00",
    "#ffd60a",
    "#34c759",
    "#00d4aa",
    "#00b0ff",
    "#5e5ce6",
    "#bf5af2",
    "#ff4fd8",
    "#ffffff",
    "#b8c0cc",
    "#6b7280",
    "#3a3f4b",
    "#101216",
    "#ff9f0a",
    "#30d158",
]


def hex_to_rgb(value: str) -> RGB:
    value = value.strip().lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    if len(value) != 6:
        raise ValueError("expected RRGGBB")
    return RGB(*(int(value[i : i + 2], 16) for i in (0, 2, 4)))


def rgb_to_hex(c: RGB) -> str:
    return f"#{c.r:02x}{c.g:02x}{c.b:02x}"


def text_colour(c: RGB) -> str:
    return "#111111" if (c.r * 299 + c.g * 587 + c.b * 114) / 1000 > 145 else "#f5f5f5"


def clamp_fps(value) -> int:
    """Clamp the live-stream rate to the range supported by the keyboard."""
    try:
        fps = int(value)
    except (TypeError, ValueError):
        return 15
    return max(1, min(30, fps))


def clamp_screen_interval(value) -> float:
    """Keep the screen-effect capture interval between 0.1 and 10 seconds."""
    try:
        interval = float(value)
    except (TypeError, ValueError):
        return 1.0
    return max(0.1, min(10.0, interval))


class ScrollFrame(ttk.Frame):
    """A vertically scrollable container for the control sidebar."""

    def __init__(self, master, palette: theme.Theme):
        super().__init__(master, style="Panel.TFrame")
        self.canvas = tk.Canvas(
            self, bg=palette.panel, highlightthickness=0, bd=0, width=340
        )
        self.scrollbar = tk.Scrollbar(
            self,
            orient="vertical",
            command=self.canvas.yview,
            width=8,
            bd=0,
            relief="flat",
            highlightthickness=0,
            elementborderwidth=0,
            troughcolor=palette.panel,
            bg=palette.panel_alt,
            activebackground=palette.muted,
        )
        self.inner = ttk.Frame(
            self.canvas, style="Panel.TFrame", padding=(2, 2, 2, 16)
        )
        self.window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        self.inner.bind(
            "<Configure>",
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfigure(self.window, width=e.width),
        )
        self.canvas.bind("<Enter>", self._wheel_on)
        self.canvas.bind("<Leave>", self._wheel_off)

    def _wheel_on(self, _event):
        self.canvas.bind_all("<MouseWheel>", self._wheel)
        self.canvas.bind_all("<Button-4>", lambda e: self.canvas.yview_scroll(-3, "units"))
        self.canvas.bind_all("<Button-5>", lambda e: self.canvas.yview_scroll(3, "units"))

    def _wheel_off(self, _event):
        self.canvas.unbind_all("<MouseWheel>")
        self.canvas.unbind_all("<Button-4>")
        self.canvas.unbind_all("<Button-5>")

    def _wheel(self, event):
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")


class Ak820App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.theme = theme.load_system_theme()
        self.title("AJAZZ AK820 Control")
        with contextlib.suppress(OSError, tk.TclError):
            self.iconphoto(True, tk.PhotoImage(file=str(icon_path())))
        self.geometry("1280x820")
        self.minsize(1060, 680)
        self.configure(bg=self.theme.bg)

        data = json.loads(layout_path().read_text(encoding="utf-8"))
        self.layout = data
        self.keys: list[dict] = data["keys"]
        self.led_count: int = data["led_count"]
        self.group_size: int = data.get("group_size", 13)
        self.base: dict[int, RGB] = {k["led"]: RGB(235, 240, 255) for k in self.keys}
        self.selected: set[int] = set()
        self.current_colour = RGB(255, 255, 255)
        self.streaming = False
        self.stop_event = threading.Event()
        self.stream_thread: threading.Thread | None = None
        self.backend = None
        self.backend_path: str | None = None
        self.backend_kind: str | None = None
        self.devices: list[hidraw.HidrawDevice] = []
        self.scan_note = ""
        self.empty_state = None
        self._empty_visible = False
        self._empty_job: str | None = None
        self.log_queue: queue.Queue[str] = queue.Queue()
        self.state_lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.params_lock = threading.Lock()
        self.params = {
            "effect": "static",
            "speed": 1.0,
            "brightness": 153,
            "base": dict(self.base),
        }
        self.frame_count = 0
        self._preview_tick = 0

        self.canvas_w = 940
        self.canvas_h = 400
        self.scale = 1.0
        self.off_x = 0.0
        self.off_y = 0.0
        self.rects: dict[int, int] = {}
        self.labels: dict[int, int] = {}
        self.last_drawn: dict[int, str] = {}

        self._build_style()
        self._build_ui()
        self.refresh_devices()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._sync_params()
        self._log(f"theme: {self.theme.summary()}")
        self._theme_signature = theme.signature()
        self.after(50, self._preview_loop)
        self.after(100, self._drain_log)
        self.after(2000, self._watch_theme)

    # ------------------------------------------------------------------ UI
    def _build_style(self) -> None:
        t = self.theme
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            ".",
            background=t.bg,
            foreground=t.text,
            fieldbackground=t.input,
            bordercolor=t.border,
            lightcolor=t.panel_alt,
            darkcolor=t.panel_alt,
            troughcolor=t.canvas,
            selectbackground=t.accent,
            selectforeground=t.accent_text,
            font=t.body_font,
        )
        style.configure("TFrame", background=t.bg)
        style.configure("Panel.TFrame", background=t.panel)
        style.configure("TLabel", background=t.bg, foreground=t.text)
        style.configure("Panel.TLabel", background=t.panel, foreground=t.text)
        style.configure("Muted.TLabel", background=t.bg, foreground=t.muted)
        style.configure("Success.TLabel", background=t.bg, foreground=t.success)
        style.configure("Warning.TLabel", background=t.bg, foreground=t.warning)
        style.configure("Danger.TLabel", background=t.bg, foreground=t.danger)
        style.configure(
            "PanelMuted.TLabel", background=t.panel, foreground=t.muted
        )
        style.configure(
            "PanelSuccess.TLabel", background=t.panel, foreground=t.success
        )
        style.configure(
            "PanelWarning.TLabel", background=t.panel, foreground=t.warning
        )
        style.configure(
            "PanelDanger.TLabel", background=t.panel, foreground=t.danger
        )
        style.configure(
            "PanelDisabled.TLabel", background=t.panel, foreground=t.disabled
        )
        style.configure(
            "Title.TLabel",
            background=t.bg,
            foreground=t.text,
            font=t.title_font,
        )
        style.configure(
            "EmptyTitle.TLabel",
            background=t.bg,
            foreground=t.text,
            font=(t.font_family, max(22, t.font_size + 13), "bold"),
        )
        style.configure(
            "EmptyBody.TLabel",
            background=t.bg,
            foreground=t.muted,
            font=(t.font_family, t.font_size + 1),
        )
        style.configure("EmptyHint.TLabel", background=t.bg, foreground=t.muted)
        style.configure(
            "Eyebrow.TLabel",
            background=t.bg,
            foreground=t.muted,
            font=t.section_font,
        )
        style.configure(
            "Section.TLabel",
            background=t.panel,
            foreground=t.muted,
            font=t.section_font,
        )
        style.configure("Field.TLabel", background=t.panel, foreground=t.muted)
        style.configure(
            "TButton",
            background=t.button,
            foreground=t.button_text,
            borderwidth=0,
            relief="flat",
            padding=(10, 6),
            font=t.body_font,
        )
        style.map(
            "TButton",
            background=[
                ("disabled", t.panel_alt),
                ("pressed", t.button_pressed),
                ("active", t.button_hover),
            ],
            foreground=[("disabled", t.disabled)],
            bordercolor=[("active", t.accent)],
        )
        style.configure(
            "Accent.TButton",
            background=t.accent,
            foreground=t.accent_text,
            borderwidth=0,
        )
        style.map(
            "Accent.TButton",
            background=[
                ("disabled", t.panel_alt),
                ("pressed", t.button_pressed),
                ("active", t.button_hover),
            ],
            foreground=[("disabled", t.disabled)],
        )
        style.configure(
            "TCombobox",
            padding=4,
            fieldbackground=t.input,
            background=t.button,
            foreground=t.text,
            arrowcolor=t.muted,
            bordercolor=t.border,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", t.input), ("disabled", t.panel_alt)],
            foreground=[("readonly", t.text), ("disabled", t.disabled)],
            selectbackground=[("readonly", t.input)],
            selectforeground=[("readonly", t.text)],
            arrowcolor=[("disabled", t.disabled)],
        )
        style.configure(
            "TEntry",
            fieldbackground=t.input,
            foreground=t.text,
            insertcolor=t.text,
            bordercolor=t.border,
        )
        style.map(
            "TEntry",
            bordercolor=[("focus", t.accent)],
            fieldbackground=[("disabled", t.panel_alt)],
            foreground=[("disabled", t.disabled)],
        )
        style.configure(
            "TSpinbox",
            fieldbackground=t.input,
            background=t.button,
            foreground=t.text,
            arrowcolor=t.muted,
            bordercolor=t.border,
        )
        style.map(
            "TSpinbox",
            bordercolor=[("focus", t.accent)],
            fieldbackground=[("disabled", t.panel_alt)],
            foreground=[("disabled", t.disabled)],
            arrowcolor=[("disabled", t.disabled)],
        )
        style.configure("TScale", background=t.bg, troughcolor=t.canvas)
        style.map("TScale", background=[("active", t.accent)])
        style.configure(
            "Panel.Horizontal.TScale",
            background=t.panel,
            troughcolor=t.canvas,
        )
        style.map(
            "Panel.Horizontal.TScale", background=[("active", t.accent)]
        )
        style.configure(
            "TCheckbutton",
            background=t.bg,
            foreground=t.text,
            indicatorbackground=t.input,
            indicatorforeground=t.accent_text,
            upperbordercolor=t.border,
            lowerbordercolor=t.border,
            focuscolor=t.accent,
        )
        style.map(
            "TCheckbutton",
            background=[("active", t.bg)],
            indicatorbackground=[("selected", t.accent), ("disabled", t.panel_alt)],
            foreground=[("disabled", t.disabled)],
        )
        style.configure(
            "Panel.TCheckbutton",
            background=t.panel,
            foreground=t.text,
            indicatorbackground=t.input,
            indicatorforeground=t.accent_text,
            upperbordercolor=t.border,
            lowerbordercolor=t.border,
            focuscolor=t.accent,
        )
        style.map(
            "Panel.TCheckbutton",
            background=[("active", t.panel)],
            indicatorbackground=[
                ("selected", t.accent),
                ("disabled", t.panel_alt),
            ],
            foreground=[("disabled", t.disabled)],
        )
        style.configure(
            "TScrollbar",
            background=t.panel_alt,
            troughcolor=t.bg,
            bordercolor=t.border,
            arrowcolor=t.muted,
            lightcolor=t.panel_alt,
            darkcolor=t.panel_alt,
        )
        style.map(
            "TScrollbar",
            background=[("active", t.button_hover), ("pressed", t.button_pressed)],
        )
        list_font = f"{{{t.font_family}}} {t.font_size}" + (
            " bold" if t.font_bold else ""
        )
        for pattern, value in (
            ("*TCombobox*Listbox.background", t.input),
            ("*TCombobox*Listbox.foreground", t.text),
            ("*TCombobox*Listbox.selectBackground", t.accent),
            ("*TCombobox*Listbox.selectForeground", t.accent_text),
            ("*TCombobox*Listbox.font", list_font),
        ):
            self.option_add(pattern, value)

    def _apply_theme(self, palette: theme.Theme) -> None:
        self.theme = palette
        self.configure(bg=palette.bg)
        self.body.configure(bg=palette.border)
        self._build_style()
        self.sidebar.canvas.configure(bg=palette.panel)
        self.sidebar.scrollbar.configure(
            troughcolor=palette.panel,
            bg=palette.panel_alt,
            activebackground=palette.accent,
        )
        self.canvas.configure(
            bg=palette.canvas,
            highlightbackground=palette.border,
            highlightcolor=palette.accent,
        )
        self.log.configure(
            bg=palette.canvas,
            fg=palette.muted,
            insertbackground=palette.text,
            font=palette.log_font,
        )
        self._draw_keys()
        self._log(f"theme updated: {palette.summary()}")

    def _watch_theme(self) -> None:
        try:
            current = theme.signature()
        except Exception:  # noqa: BLE001 - never let a theme poll break the UI
            current = self._theme_signature
        if current != self._theme_signature:
            self._theme_signature = current
            self.after(250, self._reload_theme)
        self.after(2000, self._watch_theme)

    def _reload_theme(self) -> None:
        try:
            current = theme.signature()
        except Exception:  # noqa: BLE001
            current = self._theme_signature
        if current != self._theme_signature:
            self._theme_signature = current
            self.after(250, self._reload_theme)
            return
        try:
            palette = theme.load_system_theme()
        except Exception as exc:  # noqa: BLE001 - malformed scheme is not fatal
            self._log(f"theme reload failed: {exc}")
            return
        if palette != self.theme:
            self._apply_theme(palette)

    def _build_ui(self) -> None:
        self.content = ttk.Frame(self, padding=(18, 14, 18, 12))
        self.content.pack(fill="both", expand=True)
        outer = self.content
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        header = ttk.Frame(outer)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        self.status = ttk.Label(header, text="disconnected", style="Muted.TLabel")
        self.status.pack(side="right")

        self.body = tk.PanedWindow(
            outer,
            orient="horizontal",
            bg=self.theme.border,
            sashwidth=6,
            sashrelief="flat",
            bd=0,
            relief="flat",
            showhandle=False,
        )
        self.body.grid(row=1, column=0, sticky="nsew")

        left = ttk.Frame(self.body)
        left.rowconfigure(0, weight=1)
        left.columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(
            left,
            bg=self.theme.canvas,
            bd=0,
            highlightthickness=0,
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", lambda e: self._draw_keys())
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<Button-3>", self._on_erase)

        ttk.Label(
            left,
            text="Click or drag to paint · Ctrl-click selects · Right-click erases",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(8, 0))

        self.sidebar = ScrollFrame(self.body, self.theme)
        self.sidebar.configure(width=360)
        self.body.add(left, minsize=480, stretch="always")
        self.body.add(self.sidebar, minsize=260, stretch="never")
        right = self.sidebar.inner

        def section(title: str):
            box = ttk.Frame(right, style="Panel.TFrame")
            box.pack(fill="x", pady=(0, 16))
            ttk.Label(box, text=title, style="Section.TLabel").pack(
                fill="x", pady=(0, 8)
            )
            return box

        # Device
        box = section("DEVICE")
        self.device_combo = ttk.Combobox(box, state="readonly", width=34)
        self.device_combo.pack(fill="x")
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="Refresh", command=self.refresh_devices).pack(side="left")
        ttk.Button(
            row, text="Permissions", command=self._permission_help
        ).pack(side="left", padx=(6, 0))
        self.device_note = ttk.Label(
            box, text="", style="PanelMuted.TLabel", wraplength=320
        )
        self.device_note.pack(fill="x", pady=(6, 0))

        # Colour
        box = section("COLOUR")
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x")
        self.swatch = tk.Label(
            row,
            width=4,
            bg=rgb_to_hex(self.current_colour),
            bd=0,
            relief="flat",
            highlightthickness=0,
        )
        self.swatch.pack(side="left", ipady=6)
        self.hex_var = tk.StringVar(value=rgb_to_hex(self.current_colour))
        entry = ttk.Entry(row, textvariable=self.hex_var, width=9)
        entry.pack(side="left", fill="x", expand=True, padx=(8, 6))
        entry.bind("<Return>", lambda e: self._set_hex())
        ttk.Button(row, text="Pick", command=self._pick_colour).pack(side="left")

        pal = ttk.Frame(box, style="Panel.TFrame")
        pal.pack(fill="x", pady=(8, 0))
        for i in range(8):
            pal.columnconfigure(i, weight=1)
        for i, colour in enumerate(PALETTE):
            b = tk.Button(
                pal,
                bg=colour,
                activebackground=colour,
                width=3,
                height=1,
                relief="flat",
                bd=0,
                highlightthickness=0,
                command=lambda c=colour: self._set_colour(hex_to_rgb(c)),
            )
            b.grid(row=i // 8, column=i % 8, padx=2, pady=2, sticky="ew")

        self.all_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            box,
            text="Apply to all keys",
            variable=self.all_var,
            style="Panel.TCheckbutton",
        ).pack(anchor="w", pady=(8, 0))

        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(
            row, text="Apply", style="Accent.TButton", command=self.apply_colour
        ).pack(side="left")
        ttk.Button(row, text="Blackout", command=self.blackout).pack(
            side="left", padx=(6, 0)
        )

        # Firmware effect (EVision V2 only)
        self.hw_frame = section("FIRMWARE EFFECT")
        self.hw_mode_var = tk.StringVar(value="normal")
        self.hw_bright_var = tk.IntVar(value=3)
        self.hw_speed_var = tk.IntVar(value=2)
        self.hw_dir_var = tk.StringVar(value="")
        self.hw_variant_var = tk.IntVar(value=0)
        self.hw_mode_combo = ttk.Combobox(
            self.hw_frame,
            textvariable=self.hw_mode_var,
            values=list(evision.MODES),
            state="readonly",
        )
        self.hw_mode_combo.pack(fill="x")
        self.hw_mode_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._update_hw_caps()
        )
        self.hw_bright_row = ttk.Frame(self.hw_frame, style="Panel.TFrame")
        self.hw_bright_row.pack(fill="x", pady=(8, 0))
        ttk.Label(
            self.hw_bright_row, text="Brightness", style="Field.TLabel"
        ).pack(side="left")
        ttk.Spinbox(
            self.hw_bright_row,
            from_=0,
            to=4,
            textvariable=self.hw_bright_var,
            width=4,
        ).pack(side="left", padx=(6, 14))
        ttk.Label(self.hw_bright_row, text="Speed", style="Field.TLabel").pack(
            side="left"
        )
        ttk.Spinbox(
            self.hw_bright_row,
            from_=0,
            to=4,
            textvariable=self.hw_speed_var,
            width=4,
        ).pack(side="left", padx=(6, 0))

        self.hw_dir_row = ttk.Frame(self.hw_frame, style="Panel.TFrame")
        self.hw_dir_row.pack(fill="x", pady=(8, 0))
        ttk.Label(self.hw_dir_row, text="Direction", style="Field.TLabel").pack(
            side="left"
        )
        self.hw_dir_combo = ttk.Combobox(
            self.hw_dir_row,
            textvariable=self.hw_dir_var,
            state="readonly",
        )
        self.hw_dir_combo.pack(side="left", fill="x", expand=True, padx=(6, 0))

        self.hw_variant_row = ttk.Frame(self.hw_frame, style="Panel.TFrame")
        self.hw_variant_row.pack(fill="x", pady=(8, 0))
        ttk.Label(self.hw_variant_row, text="Variant", style="Field.TLabel").pack(
            side="left"
        )
        ttk.Spinbox(
            self.hw_variant_row,
            from_=0,
            to=3,
            textvariable=self.hw_variant_var,
            width=4,
        ).pack(side="left", padx=(6, 0))

        self.hw_apply_btn = ttk.Button(
            self.hw_frame,
            text="Apply firmware effect",
            style="Accent.TButton",
            command=self.apply_hw_effect,
        )
        self.hw_apply_btn.pack(fill="x", pady=(8, 0))
        self._update_hw_caps()

        # Effect
        box = section("LIVE EFFECT")
        self.effect_var = tk.StringVar(value="static")
        self.effect_combo = ttk.Combobox(
            box, textvariable=self.effect_var, values=list(EFFECTS), state="readonly"
        )
        self.effect_combo.pack(fill="x")
        self.effect_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._update_effect_note()
        )
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x", pady=(8, 0))
        ttk.Label(row, text="Speed", style="Field.TLabel").pack(side="left")
        self.speed_var = tk.DoubleVar(value=1.0)
        ttk.Scale(
            row,
            from_=0.2,
            to=4.0,
            variable=self.speed_var,
            orient="horizontal",
            style="Panel.Horizontal.TScale",
        ).pack(side="left", fill="x", expand=True, padx=(8, 0))
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="Brightness", style="Field.TLabel").pack(side="left")
        self.bright_var = tk.DoubleVar(value=60)
        self.bright_label = ttk.Label(
            row, text="60%", style="PanelMuted.TLabel", width=5
        )
        self.bright_label.pack(side="right")
        ttk.Scale(
            box,
            from_=0,
            to=100,
            variable=self.bright_var,
            orient="horizontal",
            style="Panel.Horizontal.TScale",
            command=lambda v: self.bright_label.config(text=f"{int(float(v))}%"),
        ).pack(fill="x", pady=(2, 0))
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="FPS", style="Field.TLabel").pack(side="left")
        self.fps_var = tk.IntVar(value=15)
        self.fps_spin = ttk.Spinbox(
            row, from_=1, to=30, textvariable=self.fps_var, width=5
        )
        self.fps_spin.pack(side="left", padx=(8, 0))
        self.fps_spin.bind("<FocusOut>", self._normalise_fps)
        self.fps_spin.bind("<Return>", self._normalise_fps)
        ttk.Label(row, text="1–30", style="PanelMuted.TLabel").pack(
            side="left", padx=(6, 0)
        )

        self.screen_row = ttk.Frame(box, style="Panel.TFrame")
        ttk.Label(
            self.screen_row, text="Capture every", style="Field.TLabel"
        ).pack(side="left")
        self.screen_interval_var = tk.DoubleVar(value=1.0)
        self.screen_interval_spin = ttk.Spinbox(
            self.screen_row,
            from_=0.1,
            to=10.0,
            increment=0.1,
            format="%.1f",
            textvariable=self.screen_interval_var,
            width=5,
        )
        self.screen_interval_spin.pack(side="left", padx=(8, 0))
        self.screen_interval_spin.bind(
            "<FocusOut>", self._normalise_screen_interval
        )
        self.screen_interval_spin.bind(
            "<Return>", self._normalise_screen_interval
        )
        ttk.Label(self.screen_row, text="s", style="PanelMuted.TLabel").pack(
            side="left", padx=(4, 0)
        )

        self.effect_note = ttk.Label(
            box, text="", style="PanelMuted.TLabel", wraplength=320
        )
        self.effect_note.pack(fill="x", pady=(6, 0))
        self.screen_interval_var.trace_add(
            "write", lambda *_: self._update_effect_note()
        )
        self._update_effect_note()

        # Output
        box = section("OUTPUT")
        self.stream_btn = ttk.Button(
            box, text="Start live", style="Accent.TButton", command=self.toggle_stream
        )
        self.stream_btn.pack(fill="x")
        ttk.Button(box, text="Send once", command=self.send_once).pack(
            fill="x", pady=(6, 0)
        )
        self.store_btn = ttk.Button(
            box, text="Store per-key (persist)", command=self.store_per_key
        )
        self.store_btn.pack(fill="x", pady=(6, 0))
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x", pady=(6, 0))
        ttk.Button(row, text="Save profile", command=self.save_profile).pack(
            side="left", expand=True, fill="x"
        )
        ttk.Button(row, text="Load profile", command=self.load_profile).pack(
            side="left", expand=True, fill="x", padx=(6, 0)
        )

        # Log
        box = ttk.Frame(right, style="Panel.TFrame")
        box.pack(fill="both", expand=True)
        ttk.Label(box, text="LOG", style="Section.TLabel").pack(
            fill="x", pady=(0, 8)
        )
        self.log = tk.Text(
            box,
            height=5,
            bg=self.theme.canvas,
            fg=self.theme.muted,
            insertbackground=self.theme.text,
            font=self.theme.log_font,
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=8,
            pady=6,
            wrap="word",
        )
        self.log.pack(fill="both", expand=True)
        self.log.configure(state="disabled")

    def _update_hw_caps(self) -> None:
        try:
            mode = evision.mode_id(self.hw_mode_var.get())
        except (TypeError, ValueError):
            mode = evision.MODES["normal"]

        labels = evision.direction_labels(mode)
        if labels:
            current = self.hw_dir_var.get()
            self.hw_dir_combo.configure(values=list(labels))
            if current not in labels:
                self.hw_dir_var.set(labels[0])
            if not self.hw_dir_row.winfo_ismapped():
                self.hw_dir_row.pack(
                    fill="x", pady=(6, 0), before=self.hw_apply_btn
                )
        else:
            self.hw_dir_row.pack_forget()
            self.hw_dir_var.set("")

        if evision.supports_variant(mode):
            if not self.hw_variant_row.winfo_ismapped():
                self.hw_variant_row.pack(
                    fill="x", pady=(6, 0), before=self.hw_apply_btn
                )
        else:
            self.hw_variant_row.pack_forget()

    def _normalise_fps(self, _event=None) -> None:
        self.fps_var.set(clamp_fps(self.fps_var.get()))

    def _normalise_screen_interval(self, _event=None) -> None:
        self.screen_interval_var.set(
            round(clamp_screen_interval(self.screen_interval_var.get()), 1)
        )

    def _update_effect_note(self) -> None:
        if self.effect_var.get() != "screen":
            if self.screen_row.winfo_manager():
                self.screen_row.pack_forget()
            self.effect_note.configure(text="")
            return

        if not self.screen_row.winfo_manager():
            self.screen_row.pack(
                fill="x", pady=(8, 0), before=self.effect_note
            )

        if not screen.available():
            self.effect_note.configure(
                text="Screen effect needs Pillow (python3-pil).",
                style="PanelDanger.TLabel",
            )
            return
        error = screen.last_error()
        if error:
            self.effect_note.configure(
                text=f"Screen capture unavailable: {error}",
                style="PanelWarning.TLabel",
            )
            return
        interval = clamp_screen_interval(self.screen_interval_var.get())
        self.effect_note.configure(
            text=f"Capturing every {interval:.1f} s in the background.",
            style="PanelMuted.TLabel",
        )

    # ------------------------------------------------------------- devices
    @staticmethod
    def _kind_label(dev: hidraw.HidrawDevice) -> str:
        if dev.matches_evision_v2:
            return "V2"
        if dev.matches_ak820 and dev.has_17_byte_output:
            return "legacy"
        if (dev.vid, dev.pid) == (evision.VID, evision.PID) and dev.descriptor_error:
            return "V2?"
        return "?"

    def refresh_devices(self) -> None:
        try:
            all_devices = hidraw.list_devices()
        except Exception as exc:  # noqa: BLE001 - show any enumeration failure
            self._log(f"device enumeration failed: {exc}")
            all_devices = []
        self.devices = backends.candidates(all_devices)
        values = [f"{self._kind_label(d):6s}  {d.summary()}" for d in self.devices]
        self.device_combo["values"] = values
        if values:
            self.device_combo.current(0)
            self.status.config(text="", style="Muted.TLabel")
            best = self.devices[0]
            if best.descriptor_error and "permission" in best.descriptor_error.lower():
                self.device_note.config(
                    text="Found the keyboard, but /dev/hidraw is not readable. Install the udev rule (Permissions help).",
                    style="PanelWarning.TLabel",
                )
            else:
                self.device_note.config(
                    text=f"VID {best.vid:04x} · PID {best.pid:04x} · {self._kind_label(best)} protocol",
                    style="PanelMuted.TLabel",
                )
        else:
            self.device_combo.set("no AK820 found")
            self.status.config(text="disconnected", style="Danger.TLabel")
            if all_devices:
                self.scan_note = (
                    f"{len(all_devices)} hidraw node(s) exist, but none expose "
                    "an AK820 lighting report."
                )
            else:
                self.scan_note = "No /dev/hidraw nodes found."
            self.device_note.config(
                text=self.scan_note, style="PanelMuted.TLabel"
            )
        self._update_backend_ui()
        self._sync_device_screen()
        if self.streaming:
            self._log(
                "device list refreshed; stop and restart the stream to switch devices"
            )

    def _build_empty_state(self) -> None:
        self.empty_state = ttk.Frame(self, padding=40)
        inner = ttk.Frame(self.empty_state)
        inner.place(relx=0.5, rely=0.44, anchor="center")
        ttk.Label(
            inner, text="No AK820 detected", style="EmptyTitle.TLabel"
        ).pack()
        ttk.Label(
            inner,
            text=(
                "Connect the keyboard with its USB cable.\n"
                "This app looks for the wired RGB AK820 (320F:505B)\n"
                "or the 17-byte revision (0C45:1007)."
            ),
            style="EmptyBody.TLabel",
            justify="center",
        ).pack(pady=(12, 6))
        self.empty_scan = ttk.Label(
            inner, text="Scanning automatically every 2 seconds…", style="EmptyHint.TLabel"
        )
        self.empty_scan.pack(pady=(0, 18))
        row = ttk.Frame(inner)
        row.pack()
        ttk.Button(
            row, text="Refresh now", style="Accent.TButton", command=self.refresh_devices
        ).pack(side="left")
        ttk.Button(
            row, text="Permissions help", command=self._permission_help
        ).pack(side="left", padx=(8, 0))

    def _sync_device_screen(self) -> None:
        if self.devices:
            if self._empty_job is not None:
                try:
                    self.after_cancel(self._empty_job)
                except tk.TclError:
                    pass
                self._empty_job = None
            if self.empty_state is not None:
                self.empty_state.pack_forget()
            if not self.content.winfo_ismapped():
                self.content.pack(fill="both", expand=True)
            if self._empty_visible:
                self._empty_visible = False
                self._log("AK820 detected")
            return

        if self.streaming:
            self.stop_stream()
        self._close_backend()
        self.content.pack_forget()
        if self.empty_state is None:
            self._build_empty_state()
        self.empty_scan.configure(text=self.scan_note or "Scanning automatically every 2 seconds…")
        self.empty_state.pack(fill="both", expand=True)
        self._empty_visible = True
        if self._empty_job is None:
            self._empty_job = self.after(2000, self._auto_refresh_empty)

    def _auto_refresh_empty(self) -> None:
        self._empty_job = None
        if self.devices or not self.winfo_exists():
            return
        self.refresh_devices()

    def _selected_device(self) -> hidraw.HidrawDevice | None:
        idx = self.device_combo.current()
        if 0 <= idx < len(self.devices):
            return self.devices[idx]
        return None

    def _ensure_backend(self):
        dev = self._selected_device()
        if dev is None:
            messagebox.showerror(
                "No device",
                "No supported AK820 lighting interface was found.\n\n"
                "Run `python3 -m ak820 list` and check the udev rule.",
            )
            return None
        if self.backend is not None and self.backend_path == dev.path:
            return self.backend
        self._close_backend()
        try:
            backend = backends.open_backend(dev)
            self.backend = backend
            self.backend_path = dev.path
            self.backend_kind = backend.kind
            self._log(f"opened {backend.label} on {dev.path}")
            self._update_backend_ui()
            return backend
        except PermissionError as exc:
            messagebox.showerror("Permission denied", str(exc))
            self._log(str(exc))
        except Exception as exc:  # noqa: BLE001 - surface backend/protocol errors
            messagebox.showerror("Cannot open device", f"{dev.path}: {exc}")
            self._log(f"open failed: {exc}")
        return None

    def _close_backend(self) -> None:
        if self.backend is not None:
            try:
                self.backend.close()
            except (OSError, evision.ProtocolError) as exc:
                self._log(f"backend close failed: {exc}")
        self.backend = None
        self.backend_path = None
        self.backend_kind = None

    def _permission_help(self) -> None:
        rule = udev_rule_path()
        messagebox.showinfo(
            "hidraw permissions",
            "Install the bundled udev rule as root:\n\n"
            f"  sudo cp '{rule}' /etc/udev/rules.d/60-ak820.rules\n"
            "  sudo udevadm control --reload-rules\n"
            "  sudo udevadm trigger\n\n"
            'Then unplug/replug the keyboard. The rule uses TAG+="uaccess", so the '
            "logged-in desktop user gets access without running the app as root.",
        )

    # ------------------------------------------------------------- colours
    def _set_colour(self, colour: RGB) -> None:
        self.current_colour = colour
        self.swatch.config(bg=rgb_to_hex(colour))
        self.hex_var.set(rgb_to_hex(colour))

    def _pick_colour(self) -> None:
        _, value = colorchooser.askcolor(
            color=rgb_to_hex(self.current_colour), title="Key colour"
        )
        if value:
            self._set_colour(hex_to_rgb(value))

    def _set_hex(self) -> None:
        try:
            self._set_colour(hex_to_rgb(self.hex_var.get()))
        except ValueError:
            messagebox.showerror("Invalid colour", "Use a hex colour such as #ff2d55.")

    def apply_colour(self) -> None:
        targets = (
            range(self.led_count)
            if self.all_var.get()
            else (self.selected or {k["led"] for k in self.keys})
        )
        with self.state_lock:
            for led in targets:
                self.base[led] = self.current_colour
        self._log(
            f"painted {len(list(targets))} key(s) {rgb_to_hex(self.current_colour)}"
        )

    def blackout(self) -> None:
        with self.state_lock:
            for led in self.base:
                self.base[led] = BLACK
        backend = self._ensure_backend()
        if backend is None:
            return
        try:
            with self.write_lock:
                if backend.kind == "v2":
                    backend.send_persistent([BLACK] * self.led_count, self.keys)
                else:
                    backend.send_frame([BLACK] * self.led_count, 255)
            self._log("blackout sent")
        except Exception as exc:  # noqa: BLE001
            self._log(f"blackout failed: {exc}")

    # -------------------------------------------------------------- canvas
    def _layout_transform(self) -> None:
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        margin = 24
        lw = self.layout["canvas"]["width"]
        lh = self.layout["canvas"]["height"]
        self.scale = min((cw - 2 * margin) / lw, (ch - 2 * margin) / lh)
        self.scale = max(0.5, self.scale)
        self.off_x = (cw - lw * self.scale) / 2
        self.off_y = (ch - lh * self.scale) / 2

    def _draw_keys(self) -> None:
        self._layout_transform()
        self.canvas.delete("all")
        self.rects.clear()
        self.labels.clear()
        self.last_drawn.clear()
        for k in self.keys:
            x0 = self.off_x + k["x"] * self.scale
            y0 = self.off_y + k["y"] * self.scale
            x1 = x0 + (k["w"] - 2) * self.scale
            y1 = y0 + (k["h"] - 2) * self.scale
            colour = self.base.get(k["led"], BLACK)
            rect = self.canvas.create_rectangle(
                x0,
                y0,
                x1,
                y1,
                fill=rgb_to_hex(colour),
                outline=self.theme.border,
                width=1,
            )
            label = k["label"] or k["name"]
            if len(label) > 9:
                label = label[:8] + "…"
            font_size = max(6, int(min(9, 8 * self.scale)))
            txt = self.canvas.create_text(
                (x0 + x1) / 2,
                (y0 + y1) / 2,
                text=label,
                fill=text_colour(colour),
                font=(self.theme.font_family, font_size),
            )
            self.rects[k["led"]] = rect
            self.labels[k["led"]] = txt
            self.last_drawn[k["led"]] = rgb_to_hex(colour)
        self._refresh_selection()

    def _key_at(self, event_x: int, event_y: int) -> dict | None:
        lx = (event_x - self.off_x) / self.scale
        ly = (event_y - self.off_y) / self.scale
        for k in self.keys:
            if k["x"] <= lx <= k["x"] + k["w"] and k["y"] <= ly <= k["y"] + k["h"]:
                return k
        return None

    def _on_click(self, event) -> None:
        key = self._key_at(event.x, event.y)
        if not key:
            self.selected.clear()
            self._refresh_selection()
            return
        ctrl = bool(event.state & 0x0004)
        if ctrl:
            self.selected.symmetric_difference_update({key["led"]})
        else:
            self.selected = {key["led"]}
            with self.state_lock:
                self.base[key["led"]] = self.current_colour
        self._refresh_selection()

    def _on_drag(self, event) -> None:
        key = self._key_at(event.x, event.y)
        if not key:
            return
        self.selected.add(key["led"])
        with self.state_lock:
            self.base[key["led"]] = self.current_colour
        self._refresh_selection()

    def _on_erase(self, event) -> None:
        key = self._key_at(event.x, event.y)
        if not key:
            return
        self.selected = {key["led"]}
        with self.state_lock:
            self.base[key["led"]] = BLACK
        self._refresh_selection()

    def _refresh_selection(self) -> None:
        for led, rect in self.rects.items():
            self.canvas.itemconfig(
                rect,
                outline=(
                    self.theme.accent if led in self.selected else self.theme.border
                ),
                width=2 if led in self.selected else 1,
            )

    # -------------------------------------------------------------- effect
    def _brightness_alpha(self) -> int:
        return max(0, min(255, round(float(self.bright_var.get()) * 255 / 100)))

    def _snapshot_params(self) -> dict:
        """Read Tk variables on the main thread; safe to hand to the sender."""
        with self.state_lock:
            base = dict(self.base)
        return {
            "effect": self.effect_var.get(),
            "speed": float(self.speed_var.get()),
            "brightness": self._brightness_alpha(),
            "fps": clamp_fps(self.fps_var.get()),
            "screen_interval": clamp_screen_interval(
                self.screen_interval_var.get()
            ),
            "base": base,
        }

    def _sync_params(self) -> None:
        snapshot = self._snapshot_params()
        with self.params_lock:
            self.params = snapshot
        screen.configure_sampler(
            snapshot["effect"] == "screen", snapshot["screen_interval"]
        )

    def _current_leds(
        self, params: dict | None = None, t: float | None = None
    ) -> list[RGB]:
        t = time.monotonic() if t is None else t
        params = params or self._snapshot_params()
        return effect_leds(
            params["effect"],
            t,
            params["base"],
            self.led_count,
            self.keys,
            speed=params["speed"],
            screen_interval=params.get("screen_interval", 1.0),
        )

    def _preview_loop(self) -> None:
        slow = self._empty_visible
        try:
            if slow:
                return
            if not self.streaming and self.stream_btn.cget("text") == "Stop live":
                self.stream_btn.config(text="Start live")
            self._sync_params()
            with self.params_lock:
                params = self.params
            leds = self._current_leds(params)
            for i, colour in enumerate(leds):
                rect = self.rects.get(i)
                if rect is None:
                    continue
                hx = rgb_to_hex(colour)
                if self.last_drawn.get(i) != hx:
                    self.canvas.itemconfig(rect, fill=hx)
                    txt = self.labels.get(i)
                    if txt:
                        self.canvas.itemconfig(txt, fill=text_colour(colour))
                    self.last_drawn[i] = hx
        finally:
            self._preview_tick += 1
            if self.effect_var.get() == "screen" and self._preview_tick % 20 == 0:
                self._update_effect_note()
            self.after(250 if slow else 50, self._preview_loop)

    # -------------------------------------------------------------- output
    def _update_backend_ui(self) -> None:
        dev = self._selected_device()
        kind = self._kind_label(dev) if dev else "?"
        is_v2 = kind.startswith("V2")
        try:
            self.store_btn.config(state="normal" if is_v2 else "disabled")
        except tk.TclError:
            pass

    def _send_frame(self, backend, leds: list[RGB], brightness: int) -> None:
        if backend.kind == "v2":
            backend.send_frame(leds, brightness, self.keys)
        else:
            backend.send_frame(leds, brightness)

    def send_once(self) -> None:
        backend = self._ensure_backend()
        if backend is None:
            return
        params = self._snapshot_params()
        try:
            leds = self._current_leds(params)
            with self.write_lock:
                self._send_frame(backend, leds, params["brightness"])
            self.frame_count += 1
            self._log("sent one frame")
        except Exception as exc:  # noqa: BLE001 - surface transport/protocol errors
            self._log(f"write failed: {exc}")
            messagebox.showerror("Write failed", str(exc))
            self._close_backend()

    def store_per_key(self) -> None:
        backend = self._ensure_backend()
        if backend is None:
            return
        if backend.kind != "v2":
            messagebox.showinfo(
                "Stored colours unavailable",
                "The 17-byte protocol revision has no documented persistent colour memory. "
                "Use Send once or live streaming instead.",
            )
            return
        params = self._snapshot_params()
        try:
            # Store the painted colours, not the current animation frame.
            leds = [params["base"].get(i, BLACK) for i in range(self.led_count)]
            with self.write_lock:
                backend.send_persistent(leds, self.keys)
            self._log(
                "stored per-key colours (custom mode, area 0) and verified readback"
            )
        except Exception as exc:  # noqa: BLE001
            self._log(f"store failed: {exc}")
            messagebox.showerror("Store failed", str(exc))

    def apply_hw_effect(self) -> None:
        backend = self._ensure_backend()
        if backend is None:
            return
        if backend.kind != "v2":
            messagebox.showinfo(
                "Firmware effects unavailable",
                "Firmware effects are only documented for the EVision V2 (320F:505B) revision. "
                "Use the software Effect panel on this revision.",
            )
            return
        mode = self.hw_mode_var.get()
        fields = {
            "mode": mode,
            "brightness": int(self.hw_bright_var.get()),
            "speed": int(self.hw_speed_var.get()),
            "color": self.current_colour,
        }
        if evision.supports_direction(mode):
            fields["direction"] = evision.direction_value(
                mode, self.hw_dir_var.get()
            )
        if evision.supports_variant(mode):
            fields["variant"] = int(self.hw_variant_var.get())
        try:
            info = backend.dev.set_effect(**fields)
            self._log(
                f"firmware effect: mode={info.mode} brightness={info.brightness} "
                f"speed={info.speed} direction={info.direction} color={info.color}"
            )
        except Exception as exc:  # noqa: BLE001
            self._log(f"firmware effect failed: {exc}")
            messagebox.showerror("Firmware effect failed", str(exc))

    def toggle_stream(self) -> None:
        if self.streaming:
            self.stop_stream()
        else:
            self.start_stream()

    def start_stream(self) -> None:
        backend = self._ensure_backend()
        if backend is None:
            return
        self.streaming = True
        self.stop_event.clear()
        self.stream_btn.config(text="Stop live")
        fps = clamp_fps(self.fps_var.get())
        self.fps_var.set(fps)
        self._sync_params()
        self.stream_thread = threading.Thread(
            target=self._stream_loop, args=(backend, fps), daemon=True
        )
        self.stream_thread.start()
        self._log(f"live streaming started at {fps} fps")

    def stop_stream(self) -> None:
        self.stop_event.set()
        if self.stream_thread and self.stream_thread.is_alive():
            self.stream_thread.join(timeout=2)
        if self.backend is not None and self.backend.kind == "v2":
            try:
                self.backend.end_stream()
            except (OSError, evision.ProtocolError) as exc:
                self._log(f"stream stop failed: {exc}")
        self.streaming = False
        self.stream_btn.config(text="Start live")
        self._log("live streaming stopped")

    def _stream_loop(self, backend, fps: int) -> None:
        last_log = time.monotonic()
        frames = 0
        while not self.stop_event.is_set():
            start = time.monotonic()
            with self.params_lock:
                params = self.params
            try:
                leds = self._current_leds(params, start)
                with self.write_lock:
                    self._send_frame(backend, leds, params["brightness"])
                frames += 1
                self.frame_count += 1
            except Exception as exc:  # noqa: BLE001
                self._log(f"stream stopped: {exc}")
                break
            now = time.monotonic()
            if now - last_log >= 5.0:
                self._log(f"streaming · {frames / (now - last_log):.1f} fps")
                last_log = now
                frames = 0
            elapsed = time.monotonic() - start
            time.sleep(max(0.0, 1.0 / fps - elapsed))
        self.streaming = False

    # ------------------------------------------------------------- profiles
    def save_profile(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Save AK820 profile",
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
        )
        if not path:
            return
        with self.state_lock:
            colours = {str(led): rgb_to_hex(c) for led, c in self.base.items()}
        pathlib.Path(path).write_text(
            json.dumps({"model": "ak820", "colors": colours}, indent=2),
            encoding="utf-8",
        )
        self._log(f"saved profile {path}")

    def load_profile(self) -> None:
        path = filedialog.askopenfilename(
            title="Load AK820 profile", filetypes=[("JSON", "*.json")]
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            colours = data.get("colors", {})
            with self.state_lock:
                for led, value in colours.items():
                    self.base[int(led)] = hex_to_rgb(value)
            self._log(f"loaded profile {path}")
        except Exception as exc:  # noqa: BLE001 - user-provided file
            messagebox.showerror("Invalid profile", str(exc))

    # ----------------------------------------------------------------- misc
    def _log(self, message: str) -> None:
        self.log_queue.put(f"{time.strftime('%H:%M:%S')}  {message}")

    def _drain_log(self) -> None:
        try:
            while True:
                message = self.log_queue.get_nowait()
                self.log.configure(state="normal")
                self.log.insert("end", message + "\n")
                self.log.see("end")
                self.log.configure(state="disabled")
        except queue.Empty:
            pass
        self.after(100, self._drain_log)

    def on_close(self) -> None:
        if self._empty_job is not None:
            try:
                self.after_cancel(self._empty_job)
            except tk.TclError:
                pass
            self._empty_job = None
        self.stop_stream()
        screen.stop_sampler()
        self._close_backend()
        try:
            for job in self.tk.call("after", "info"):
                self.after_cancel(job)
        except tk.TclError:
            pass
        self.destroy()


def run() -> None:
    app = Ak820App()
    app.mainloop()
