"""KDE Plasma palette/font detection for the Tk frontend.

Tk cannot load a Qt widget style, so this module reads the *active KDE colour
scheme* and the KDE fonts and maps them onto the ttk ``clam`` theme.  The result
is a flat Breeze-like look using the user's actual window, view, button,
selection and semantic colours.

Resolution order:
  1. ``AK820_THEME`` if set (``dark``, ``light``, ``kde`` or a .colors path)
  2. KDE Plasma (``kdeglobals`` + the named .colors scheme)
  3. the built-in dark palette

Only read-only configuration is accessed; no KDE settings are changed.
"""
from __future__ import annotations

import configparser
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

FALLBACK_DARK = {
    "bg": "#15171c",
    "panel": "#1d2027",
    "panel_alt": "#252934",
    "canvas": "#0d0f13",
    "input": "#11141a",
    "border": "#2a303d",
    "text": "#e9edf5",
    "muted": "#8b95a9",
    "accent": "#7c5cff",
    "accent_text": "#ffffff",
    "button": "#2a2e38",
    "button_text": "#e9edf5",
    "button_hover": "#353b48",
    "button_pressed": "#20242c",
    "disabled": "#6b7280",
    "success": "#6ee7a8",
    "warning": "#ffb86b",
    "danger": "#ff7b72",
}
FALLBACK_LIGHT = {
    "bg": "#eff0f3",
    "panel": "#f7f8fa",
    "panel_alt": "#e9ebf0",
    "canvas": "#d9dce3",
    "input": "#ffffff",
    "border": "#c6cad3",
    "text": "#1b1e25",
    "muted": "#5f6675",
    "accent": "#3b6fd4",
    "accent_text": "#ffffff",
    "button": "#ffffff",
    "button_text": "#1b1e25",
    "button_hover": "#e4e7ed",
    "button_pressed": "#d5d9e1",
    "disabled": "#9aa1af",
    "success": "#18794e",
    "warning": "#9a5b00",
    "danger": "#b42318",
}


@dataclass(frozen=True)
class Theme:
    name: str
    source: str
    dark: bool
    bg: str
    panel: str
    panel_alt: str
    canvas: str
    input: str
    border: str
    text: str
    muted: str
    accent: str
    accent_text: str
    button: str
    button_text: str
    button_hover: str
    button_pressed: str
    disabled: str
    success: str
    warning: str
    danger: str
    font_family: str
    font_size: int
    font_bold: bool
    mono_family: str
    mono_size: int

    @property
    def title_font(self):
        return (self.font_family, self.font_size + 4, "bold")

    @property
    def section_font(self):
        return (self.font_family, max(8, self.font_size - 1), "bold")

    @property
    def body_font(self):
        return (self.font_family, self.font_size, "bold" if self.font_bold else "normal")

    @property
    def small_font(self):
        return (self.font_family, max(7, self.font_size - 1))

    @property
    def log_font(self):
        return (self.mono_family, max(7, self.mono_size - 1))

    def summary(self) -> str:
        mode = "dark" if self.dark else "light"
        return f"{self.name} ({mode}, {self.font_family} {self.font_size}) via {self.source}"

    def tk_palette(self) -> dict[str, str]:
        return {
            "background": self.bg,
            "foreground": self.text,
            "activeBackground": self.button_hover,
            "activeForeground": self.text,
            "highlightColor": self.accent,
            "highlightBackground": self.border,
            "selectBackground": self.accent,
            "selectForeground": self.accent_text,
            "troughColor": self.border,
            "disabledForeground": self.disabled,
            "insertBackground": self.accent,
        }


def _clamp(v: float) -> int:
    return max(0, min(255, round(v)))


def parse_color(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    if not value:
        return None
    if value.startswith("#"):
        hexdigits = value[1:]
        if len(hexdigits) == 8:  # AARRGGBB -> RRGGBB
            hexdigits = hexdigits[2:]
        if len(hexdigits) == 6 and all(c in "0123456789abcdefABCDEF" for c in hexdigits):
            return "#" + hexdigits.lower()
        return None
    if value.startswith("rgb"):
        inner = value[value.find("(") + 1 : value.rfind(")")]
        parts = [p.strip() for p in inner.split(",")[:3]]
        if len(parts) == 3:
            try:
                return "#" + "".join(f"{_clamp(float(p)):02x}" for p in parts)
            except ValueError:
                return None
    parts = [p.strip() for p in value.split(",")]
    if len(parts) >= 3:
        try:
            return "#" + "".join(f"{_clamp(float(p)):02x}" for p in parts[:3])
        except ValueError:
            return None
    return None


def _rgb(hexcolor: str) -> tuple[int, int, int]:
    c = parse_color(hexcolor) or "#000000"
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#" + "".join(f"{_clamp(c):02x}" for c in rgb)


def mix(a: str, b: str, t: float) -> str:
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    t = max(0.0, min(1.0, t))
    return _hex((ra + (rb - ra) * t, ga + (gb - ga) * t, ba + (bb - ba) * t))


def luminance(hexcolor: str) -> float:
    r, g, b = (c / 255 for c in _rgb(hexcolor))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def best_text(bg: str, preferred: str | None = None) -> str:
    if preferred and contrast(bg, preferred) >= 3.2:
        return preferred
    return "#0b0d12" if luminance(bg) > 0.55 else "#f7f9ff"


def _parse_font(value: str | None, fallback_family: str = "Sans", fallback_size: int = 10):
    if not value:
        return fallback_family, fallback_size, False
    parts = [p.strip() for p in value.split(",")]
    family = parts[0] if parts and parts[0] else fallback_family
    size = fallback_size
    if len(parts) > 1:
        try:
            parsed = int(parts[1])
            if 5 <= parsed <= 48:
                size = parsed
        except ValueError:
            pass
    bold = False
    if len(parts) > 4:
        try:
            weight = int(parts[4])
            bold = weight >= 600 if weight > 99 else weight >= 60
        except ValueError:
            pass
    return family, size, bold


def _read_ini(path: Path) -> configparser.RawConfigParser:
    parser = configparser.RawConfigParser(strict=False, interpolation=None)
    parser.optionxform = str
    try:
        parser.read(path, encoding="utf-8")
    except (OSError, configparser.Error):
        pass
    return parser


def _kdeglobals_paths() -> list[Path]:
    paths = [Path("/etc/xdg/kdeglobals")]
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        paths.append(Path(xdg) / "kdeglobals")
    paths.append(Path.home() / ".config" / "kdeglobals")
    # Deduplicate while preserving order.
    seen = set()
    out = []
    for path in paths:
        if path not in seen:
            seen.add(path)
            out.append(path)
    return out


def _scheme_paths(name: str) -> list[Path]:
    if not name:
        return []
    name = name.strip()
    direct = Path(name).expanduser()
    if direct.is_file():
        return [direct]
    filename = name if name.endswith(".colors") else name + ".colors"
    roots = []
    xdg_data = os.environ.get("XDG_DATA_HOME")
    if xdg_data:
        roots.append(Path(xdg_data))
    roots.append(Path.home() / ".local" / "share")
    for entry in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":"):
        if entry:
            roots.append(Path(entry))
    roots += [Path("/usr/share"), Path("/usr/local/share")]
    seen = set()
    out = []
    for root in roots:
        path = root / "color-schemes" / filename
        if path not in seen:
            seen.add(path)
            out.append(path)
    return out


def _kread(group: str, key: str) -> str | None:
    for exe in ("kreadconfig6", "kreadconfig5"):
        if shutil.which(exe):
            try:
                out = subprocess.run(
                    [exe, "--file", "kdeglobals", "--group", group, "--key", key],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
                if out.returncode == 0 and out.stdout.strip():
                    return out.stdout.strip()
            except (OSError, subprocess.SubprocessError):
                pass
    return None


def _color_from(parsers: list[configparser.RawConfigParser], group: str, key: str) -> str | None:
    for parser in parsers:
        if parser.has_option(group, key):
            parsed = parse_color(parser.get(group, key))
            if parsed:
                return parsed
    return parse_color(_kread(group, key))


def _option(parsers: list[configparser.RawConfigParser], group: str, key: str) -> str | None:
    for parser in parsers:
        if parser.has_option(group, key):
            value = parser.get(group, key).strip()
            if value:
                return value
    return _kread(group, key)


def is_kde_session() -> bool:
    if os.environ.get("KDE_FULL_SESSION", "").lower() in {"true", "1"}:
        return True
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "") + ":" + os.environ.get("DESKTOP_SESSION", "")
    if "kde" in desktop.lower() or "plasma" in desktop.lower():
        return True
    return any(path.exists() for path in _kdeglobals_paths())


def _build_theme(name: str, source: str, colors: dict[str, str], font: str | None,
                 fixed: str | None, dark: bool | None = None) -> Theme:
    bg = colors["bg"]
    text = colors["text"]
    dark = luminance(bg) < 0.5 if dark is None else dark
    family, size, bold = _parse_font(font)
    mono_family, mono_size, _ = _parse_font(fixed, "Monospace", size)
    return Theme(
        name=name,
        source=source,
        dark=dark,
        bg=bg,
        panel=colors["panel"],
        panel_alt=colors["panel_alt"],
        canvas=colors["canvas"],
        input=colors["input"],
        border=colors["border"],
        text=text,
        muted=colors["muted"],
        accent=colors["accent"],
        accent_text=colors["accent_text"],
        button=colors["button"],
        button_text=colors["button_text"],
        button_hover=colors["button_hover"],
        button_pressed=colors["button_pressed"],
        disabled=colors["disabled"],
        success=colors["success"],
        warning=colors["warning"],
        danger=colors["danger"],
        font_family=family,
        font_size=size,
        font_bold=bold,
        mono_family=mono_family,
        mono_size=mono_size,
    )


def fallback_theme(dark: bool = True, name: str | None = None) -> Theme:
    palette = dict(FALLBACK_DARK if dark else FALLBACK_LIGHT)
    name = name or ("Built-in dark" if dark else "Built-in light")
    family = "Sans"
    return _build_theme(name, "built-in fallback", palette, f"{family},10,-1,5,400", "Monospace,10,-1,5,400", dark)


def load_kde_theme() -> Theme:
    kdeglobals = configparser.RawConfigParser(strict=False, interpolation=None)
    kdeglobals.optionxform = str
    for path in _kdeglobals_paths():
        if path.is_file():
            try:
                kdeglobals.read(path, encoding="utf-8")
            except (OSError, configparser.Error):
                pass
    scheme_name = _option([kdeglobals], "General", "ColorScheme") or ""
    scheme = configparser.RawConfigParser(strict=False, interpolation=None)
    scheme.optionxform = str
    scheme_file = None
    for path in _scheme_paths(scheme_name):
        if path.is_file():
            try:
                scheme.read(path, encoding="utf-8")
                scheme_file = path
                break
            except (OSError, configparser.Error):
                continue
    parsers = [kdeglobals, scheme]
    source = f"{scheme_file or 'kdeglobals'} + kdeglobals"

    def c(group: str, key: str, fallback: str) -> str:
        return _color_from(parsers, group, key) or fallback

    window_bg = c("Colors:Window", "BackgroundNormal", FALLBACK_DARK["bg"])
    window_fg = c("Colors:Window", "ForegroundNormal", FALLBACK_DARK["text"])
    view_bg = c("Colors:View", "BackgroundNormal", window_bg)
    button_bg = c("Colors:Button", "BackgroundNormal", window_bg)
    button_fg = c("Colors:Button", "ForegroundNormal", window_fg)
    selection_bg = c("Colors:Selection", "BackgroundNormal", FALLBACK_DARK["accent"])
    selection_fg = c("Colors:Selection", "ForegroundNormal", "")
    inactive = c("Colors:Window", "ForegroundInactive", mix(window_fg, window_bg, 0.45))
    negative = c("Colors:Window", "ForegroundNegative", FALLBACK_DARK["danger"])
    positive = c("Colors:Window", "ForegroundPositive", FALLBACK_DARK["success"])
    neutral = c("Colors:Window", "ForegroundNeutral", FALLBACK_DARK["warning"])

    dark = luminance(window_bg) < 0.5
    accent = selection_bg
    accent_text = best_text(accent, selection_fg or None)
    border = mix(window_bg, window_fg, 0.20)
    panel = view_bg
    canvas = mix(view_bg, "#000000", 0.32 if dark else 0.10)
    input_bg = view_bg
    button_hover = mix(button_bg, accent, 0.22)
    button_pressed = mix(button_bg, accent, 0.34)
    colors = {
        "bg": window_bg,
        "panel": panel,
        "panel_alt": mix(panel, window_fg, 0.055),
        "canvas": canvas,
        "input": input_bg,
        "border": border,
        "text": window_fg,
        "muted": mix(inactive, window_bg, 0.18),
        "accent": accent,
        "accent_text": accent_text,
        "button": button_bg,
        "button_text": button_fg,
        "button_hover": button_hover,
        "button_pressed": button_pressed,
        "disabled": mix(window_fg, window_bg, 0.58),
        "success": positive,
        "warning": neutral,
        "danger": negative,
    }
    font = _option([kdeglobals], "General", "font")
    fixed = _option([kdeglobals], "General", "fixed")
    return _build_theme(scheme_name or "KDE Plasma", source, colors, font, fixed, dark)


def source_paths() -> list[Path]:
    """Existing config files that influence :func:`load_system_theme`."""
    override = (os.environ.get("AK820_THEME") or "").strip()
    if override.lower() in {"dark", "light"}:
        return []
    if override and override.lower() not in {"kde", "auto"}:
        path = Path(override).expanduser()
        return [path] if path.is_file() else []
    existing = [path for path in _kdeglobals_paths() if path.is_file()]
    if not existing:
        return []
    parser = configparser.RawConfigParser(strict=False, interpolation=None)
    parser.optionxform = str
    for path in existing:
        try:
            parser.read(path, encoding="utf-8")
        except (OSError, configparser.Error):
            pass
    scheme_name = _option([parser], "General", "ColorScheme") or ""
    paths = existing + [path for path in _scheme_paths(scheme_name) if path.is_file()]
    seen = set()
    out = []
    for path in paths:
        if path not in seen:
            seen.add(path)
            out.append(path)
    return out


def signature() -> tuple[tuple[str, int, int], ...]:
    """Cheap fingerprint used to detect live KDE colour/font changes."""
    entries = []
    for path in source_paths():
        try:
            stat = path.stat()
        except OSError:
            continue
        entries.append((str(path), stat.st_mtime_ns, stat.st_size))
    return tuple(entries)


def load_system_theme(override: str | None = None) -> Theme:
    override = (override or os.environ.get("AK820_THEME") or "").strip()
    if override.lower() in {"dark", "light"}:
        return fallback_theme(override.lower() == "dark", f"Built-in {override.lower()}")
    if override and override.lower() not in {"kde", "auto"}:
        path = Path(override).expanduser()
        if path.is_file():
            parser = _read_ini(path)
            parser2 = configparser.RawConfigParser(strict=False, interpolation=None)
            parser2.optionxform = str
            parsers = [parser, parser2]
            def c(group, key, fallback):
                return _color_from(parsers, group, key) or fallback
            window_bg = c("Colors:Window", "BackgroundNormal", FALLBACK_DARK["bg"])
            window_fg = c("Colors:Window", "ForegroundNormal", FALLBACK_DARK["text"])
            view_bg = c("Colors:View", "BackgroundNormal", window_bg)
            button_bg = c("Colors:Button", "BackgroundNormal", window_bg)
            selection_bg = c("Colors:Selection", "BackgroundNormal", FALLBACK_DARK["accent"])
            selection_fg = c("Colors:Selection", "ForegroundNormal", "")
            dark = luminance(window_bg) < 0.5
            colors = {
                "bg": window_bg,
                "panel": view_bg,
                "panel_alt": mix(view_bg, window_fg, 0.055),
                "canvas": mix(view_bg, "#000000", 0.32 if dark else 0.10),
                "input": view_bg,
                "border": mix(window_bg, window_fg, 0.20),
                "text": window_fg,
                "muted": mix(c("Colors:Window", "ForegroundInactive", mix(window_fg, window_bg, 0.45)), window_bg, 0.18),
                "accent": selection_bg,
                "accent_text": best_text(selection_bg, selection_fg or None),
                "button": button_bg,
                "button_text": c("Colors:Button", "ForegroundNormal", window_fg),
                "button_hover": mix(button_bg, selection_bg, 0.22),
                "button_pressed": mix(button_bg, selection_bg, 0.34),
                "disabled": mix(window_fg, window_bg, 0.58),
                "success": c("Colors:Window", "ForegroundPositive", FALLBACK_DARK["success"]),
                "warning": c("Colors:Window", "ForegroundNeutral", FALLBACK_DARK["warning"]),
                "danger": c("Colors:Window", "ForegroundNegative", FALLBACK_DARK["danger"]),
            }
            return _build_theme(path.stem, f"color scheme {path}", colors, None, None, dark)
    if override.lower() == "kde" or is_kde_session():
        try:
            return load_kde_theme()
        except Exception:  # noqa: BLE001 - fall back if KDE files are malformed
            return fallback_theme(True)
    return fallback_theme(True)


if __name__ == "__main__":
    theme = load_system_theme()
    print(theme.summary())
    for field in (
        "bg", "panel", "panel_alt", "canvas", "input", "border", "text", "muted",
        "accent", "accent_text", "button", "button_text", "button_hover",
        "button_pressed", "disabled", "success", "warning", "danger",
    ):
        print(f"{field:14s} {getattr(theme, field)}")
