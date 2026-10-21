"""Tkinter desktop UI for the AJAZZ AK820 (wired RGB)."""

from __future__ import annotations

import json
import pathlib
import queue
import threading
import time
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk

from . import backends, evision, hidraw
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


class ScrollFrame(ttk.Frame):
    """A vertically scrollable container for the control sidebar."""

    def __init__(self, master):
        super().__init__(master, style="Panel.TFrame")
        self.canvas = tk.Canvas(self, bg="#15171c", highlightthickness=0, bd=0, width=340)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas, style="Panel.TFrame", padding=14)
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
        self.title("AJAZZ AK820 Control")
        try:
            self.iconphoto(True, tk.PhotoImage(file=str(icon_path())))
        except Exception:
            pass
        self.geometry("1280x860")
        self.minsize(1080, 640)
        self.configure(bg="#15171c")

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
        self.after(50, self._preview_loop)
        self.after(100, self._drain_log)

    # ------------------------------------------------------------------ UI
    def _build_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        bg = "#15171c"
        panel = "#1d2027"
        fg = "#e8eaf0"
        accent = "#7c5cff"
        style.configure(".", background=bg, foreground=fg, fieldbackground=panel)
        style.configure("TFrame", background=bg)
        style.configure("Panel.TFrame", background=panel)
        style.configure("TLabel", background=bg, foreground=fg)
        style.configure("Panel.TLabel", background=panel, foreground=fg)
        style.configure("Muted.TLabel", background=bg, foreground="#8b93a7")
        style.configure(
            "Title.TLabel",
            background=bg,
            foreground="#ffffff",
            font=("TkDefaultFont", 16, "bold"),
        )
        style.configure(
            "TButton",
            background="#2a2e38",
            foreground=fg,
            borderwidth=0,
            padding=(10, 6),
        )
        style.map("TButton", background=[("active", "#353b48")])
        style.configure("Accent.TButton", background=accent, foreground="#ffffff")
        style.map("Accent.TButton", background=[("active", "#8f74ff")])
        style.configure("TCombobox", padding=4)
        style.configure("TScale", background=bg)
        style.configure("TCheckbutton", background=bg, foreground=fg)
        style.configure("TLabelframe", background=bg, foreground="#b9c0d4")
        style.configure("TLabelframe.Label", background=bg, foreground="#b9c0d4")

    def _build_ui(self) -> None:
        outer = ttk.Frame(self, padding=14)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.columnconfigure(1, weight=0, minsize=380)
        outer.rowconfigure(1, weight=1)

        header = ttk.Frame(outer)
        header.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        ttk.Label(header, text="AJAZZ AK820", style="Title.TLabel").pack(side="left")
        ttk.Label(
            header, text="  wired RGB · per-key HID control", style="Muted.TLabel"
        ).pack(side="left", pady=(6, 0))
        self.status = ttk.Label(header, text="disconnected", style="Muted.TLabel")
        self.status.pack(side="right")

        left = ttk.Frame(outer)
        left.grid(row=1, column=0, sticky="nsew")
        left.rowconfigure(0, weight=1)
        left.columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(
            left, bg="#0d0f13", highlightthickness=1, highlightbackground="#2a2e38"
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", lambda e: self._draw_keys())
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<Button-3>", self._on_erase)

        hint = ttk.Label(
            left,
            text="Click a key to paint it · drag to paint several · Ctrl+click to select without painting · right-click to erase",
            style="Muted.TLabel",
        )
        hint.grid(row=1, column=0, sticky="w", pady=(8, 0))

        sidebar = ScrollFrame(outer)
        sidebar.grid(row=1, column=1, sticky="nsew", padx=(14, 0))
        sidebar.configure(width=360)
        right = sidebar.inner

        # Device
        box = ttk.LabelFrame(right, text=" Device ", padding=10, style="TLabelframe")
        box.pack(fill="x", pady=(0, 10))
        self.device_combo = ttk.Combobox(box, state="readonly", width=34)
        self.device_combo.pack(fill="x")
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="Refresh", command=self.refresh_devices).pack(side="left")
        ttk.Button(row, text="Permissions help", command=self._permission_help).pack(
            side="left", padx=(6, 0)
        )
        self.device_note = ttk.Label(box, text="", style="Panel.TLabel", wraplength=300)
        self.device_note.pack(fill="x", pady=(6, 0))

        # Colour
        box = ttk.LabelFrame(right, text=" Colour ", padding=10, style="TLabelframe")
        box.pack(fill="x", pady=(0, 10))
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x")
        self.swatch = tk.Label(
            row, width=6, bg=rgb_to_hex(self.current_colour), relief="flat"
        )
        self.swatch.pack(side="left", ipady=8)
        self.hex_var = tk.StringVar(value=rgb_to_hex(self.current_colour))
        entry = ttk.Entry(row, textvariable=self.hex_var, width=10)
        entry.pack(side="left", padx=(8, 4))
        entry.bind("<Return>", lambda e: self._set_hex())
        ttk.Button(row, text="Pick…", command=self._pick_colour).pack(side="left")
        ttk.Button(row, text="Hex", command=self._set_hex).pack(
            side="left", padx=(4, 0)
        )

        pal = ttk.Frame(box, style="Panel.TFrame")
        pal.pack(fill="x", pady=(8, 0))
        for i, colour in enumerate(PALETTE):
            b = tk.Button(
                pal,
                bg=colour,
                width=2,
                height=1,
                relief="flat",
                bd=1,
                highlightthickness=0,
                command=lambda c=colour: self._set_colour(hex_to_rgb(c)),
            )
            b.grid(row=i // 8, column=i % 8, padx=2, pady=2, sticky="ew")

        self.all_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            box, text="Apply to all keys", variable=self.all_var, style="TCheckbutton"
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
        self.hw_frame = ttk.LabelFrame(
            right, text=" Firmware effect (V2) ", padding=10, style="TLabelframe"
        )
        self.hw_frame.pack(fill="x", pady=(0, 10))
        self.hw_mode_var = tk.StringVar(value="normal")
        self.hw_bright_var = tk.IntVar(value=3)
        self.hw_speed_var = tk.IntVar(value=2)
        self.hw_dir_var = tk.IntVar(value=0)
        self.hw_variant_var = tk.IntVar(value=0)
        ttk.Combobox(
            self.hw_frame,
            textvariable=self.hw_mode_var,
            values=list(evision.MODES),
            state="readonly",
        ).pack(fill="x")
        row = ttk.Frame(self.hw_frame, style="Panel.TFrame")
        row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="Bright", style="Panel.TLabel").pack(side="left")
        ttk.Spinbox(row, from_=0, to=4, textvariable=self.hw_bright_var, width=4).pack(
            side="left", padx=(4, 10)
        )
        ttk.Label(row, text="Speed", style="Panel.TLabel").pack(side="left")
        ttk.Spinbox(row, from_=0, to=4, textvariable=self.hw_speed_var, width=4).pack(
            side="left", padx=(4, 10)
        )
        ttk.Label(row, text="Dir", style="Panel.TLabel").pack(side="left")
        ttk.Combobox(
            row, textvariable=self.hw_dir_var, values=[0, 1], width=3, state="readonly"
        ).pack(side="left", padx=(4, 0))
        row = ttk.Frame(self.hw_frame, style="Panel.TFrame")
        row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="Variant", style="Panel.TLabel").pack(side="left")
        ttk.Spinbox(row, from_=0, to=3, textvariable=self.hw_variant_var, width=4).pack(
            side="left", padx=(4, 8)
        )
        ttk.Button(
            row,
            text="Apply firmware effect",
            style="Accent.TButton",
            command=self.apply_hw_effect,
        ).pack(side="left", fill="x", expand=True)
        self.hw_note = ttk.Label(
            self.hw_frame,
            text="available on 320F:505B; stored on the keyboard",
            style="Panel.TLabel",
        )
        self.hw_note.pack(fill="x", pady=(6, 0))

        # Effect
        box = ttk.LabelFrame(right, text=" Effect ", padding=10, style="TLabelframe")
        box.pack(fill="x", pady=(0, 10))
        self.effect_var = tk.StringVar(value="static")
        ttk.Combobox(
            box, textvariable=self.effect_var, values=list(EFFECTS), state="readonly"
        ).pack(fill="x")
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x", pady=(8, 0))
        ttk.Label(row, text="Speed", style="Panel.TLabel").pack(side="left")
        self.speed_var = tk.DoubleVar(value=1.0)
        ttk.Scale(
            row, from_=0.2, to=4.0, variable=self.speed_var, orient="horizontal"
        ).pack(side="left", fill="x", expand=True, padx=(8, 0))
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="Brightness", style="Panel.TLabel").pack(side="left")
        self.bright_var = tk.DoubleVar(value=60)
        self.bright_label = ttk.Label(row, text="60%", style="Panel.TLabel", width=5)
        self.bright_label.pack(side="right")
        ttk.Scale(
            box,
            from_=0,
            to=100,
            variable=self.bright_var,
            orient="horizontal",
            command=lambda v: self.bright_label.config(text=f"{int(float(v))}%"),
        ).pack(fill="x", pady=(2, 0))
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="FPS", style="Panel.TLabel").pack(side="left")
        self.fps_var = tk.IntVar(value=15)
        ttk.Spinbox(row, from_=1, to=30, textvariable=self.fps_var, width=5).pack(
            side="left", padx=(8, 0)
        )

        # Actions
        box = ttk.Frame(right, style="Panel.TFrame")
        box.pack(fill="x", pady=(0, 10))
        ttk.Button(
            box, text="Send once", style="Accent.TButton", command=self.send_once
        ).pack(fill="x")
        self.stream_btn = ttk.Button(box, text="Start live", command=self.toggle_stream)
        self.stream_btn.pack(fill="x", pady=(6, 0))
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
        box = ttk.LabelFrame(right, text=" Log ", padding=6, style="TLabelframe")
        box.pack(fill="both", expand=True)
        self.log = tk.Text(
            box,
            height=7,
            bg="#0d0f13",
            fg="#aab3c5",
            insertbackground="#fff",
            relief="flat",
            wrap="word",
        )
        self.log.pack(fill="both", expand=True)
        self.log.configure(state="disabled")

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
            self.status.config(
                text=f"{len(values)} AK820 interface(s) found", foreground="#8ef0b5"
            )
            best = self.devices[0]
            if best.descriptor_error and "permission" in best.descriptor_error.lower():
                self.device_note.config(
                    text="Found the keyboard, but /dev/hidraw is not readable. Install the udev rule (Permissions help).",
                    foreground="#ffb86b",
                )
            else:
                self.device_note.config(
                    text=f"VID {best.vid:04x} · PID {best.pid:04x} · {self._kind_label(best)} protocol",
                    foreground="#9aa4b8",
                )
        else:
            self.device_combo.set("no AK820 found")
            self.status.config(text="disconnected", foreground="#ff7b72")
            if all_devices:
                self.device_note.config(
                    text=f"{len(all_devices)} hidraw node(s) exist, but none expose an AK820 lighting report.",
                    foreground="#9aa4b8",
                )
            else:
                self.device_note.config(
                    text="No /dev/hidraw nodes found.", foreground="#9aa4b8"
                )
        self._update_backend_ui()
        if self.streaming:
            self._log(
                "device list refreshed; stop and restart the stream to switch devices"
            )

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
            except Exception:
                pass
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
            range(0, self.led_count)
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
                x0, y0, x1, y1, fill=rgb_to_hex(colour), outline="#2b3040", width=1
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
                font=("TkDefaultFont", font_size),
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
                outline="#ffffff" if led in self.selected else "#2b3040",
                width=2 if led in self.selected else 1,
            )

    # -------------------------------------------------------------- effect
    def _brightness_alpha(self) -> int:
        return max(0, min(255, int(round(float(self.bright_var.get()) * 255 / 100))))

    def _snapshot_params(self) -> dict:
        """Read Tk variables on the main thread; safe to hand to the sender."""
        with self.state_lock:
            base = dict(self.base)
        return {
            "effect": self.effect_var.get(),
            "speed": float(self.speed_var.get()),
            "brightness": self._brightness_alpha(),
            "base": base,
        }

    def _sync_params(self) -> None:
        snapshot = self._snapshot_params()
        with self.params_lock:
            self.params = snapshot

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
        )

    def _preview_loop(self) -> None:
        try:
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
            self.after(50, self._preview_loop)

    # -------------------------------------------------------------- output
    def _update_backend_ui(self) -> None:
        dev = self._selected_device()
        kind = self._kind_label(dev) if dev else "?"
        is_v2 = kind.startswith("V2")
        self.hw_note.config(
            text=(
                "stored on the keyboard (320F:505B)"
                if is_v2
                else "only available on the EVision V2 revision (320F:505B)"
            ),
            foreground="#9aa4b8" if is_v2 else "#6b7280",
        )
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
        try:
            info = backend.dev.set_effect(
                mode=self.hw_mode_var.get(),
                brightness=int(self.hw_bright_var.get()),
                speed=int(self.hw_speed_var.get()),
                direction=int(self.hw_dir_var.get()),
                color=self.current_colour,
                variant=int(self.hw_variant_var.get()),
            )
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
        fps = max(1, min(30, int(self.fps_var.get())))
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
            except Exception:
                pass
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
            data = json.loads(open(path, encoding="utf-8").read())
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
        self.stop_stream()
        self._close_backend()
        self.destroy()


def run() -> None:
    app = Ak820App()
    app.mainloop()
