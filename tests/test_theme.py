"""Tests for KDE Plasma theme detection and the Tk live-theme watcher."""

from __future__ import annotations

import os
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "linux"))

from ak820 import theme


def scheme_text(
    window_bg: str = "#2a2f41",
    view_bg: str = "#1a1b26",
    button_bg: str = "#3b4261",
    selection_bg: str = "#7aa2f7",
) -> str:
    return f"""[General]
ColorScheme=Test Scheme

[Colors:Window]
BackgroundNormal={window_bg}
ForegroundNormal=#c0caf5
ForegroundInactive=#a9b1d6
ForegroundNegative=#f7768e
ForegroundNeutral=#bb9af7
ForegroundPositive=#9ece6a

[Colors:View]
BackgroundNormal={view_bg}
ForegroundNormal=#c0caf5
ForegroundInactive=#a9b1d6

[Colors:Button]
BackgroundNormal={button_bg}
ForegroundNormal=#c0caf5

[Colors:Selection]
BackgroundNormal={selection_bg}
ForegroundNormal=#9ece6a
"""


class ThemeParsingTest(unittest.TestCase):
    def test_parse_colour_variants(self):
        self.assertEqual(theme.parse_color("#112233"), "#112233")
        self.assertEqual(theme.parse_color("#ff112233"), "#112233")
        self.assertEqual(theme.parse_color("  #ABCDEF "), "#abcdef")
        self.assertEqual(theme.parse_color("rgb(255, 128, 0)"), "#ff8000")
        self.assertEqual(theme.parse_color("255,128,0"), "#ff8000")
        self.assertIsNone(theme.parse_color(""))
        self.assertIsNone(theme.parse_color("not a colour"))
        self.assertIsNone(theme.parse_color("#12345"))

    def test_colour_math(self):
        self.assertEqual(theme.mix("#000000", "#ffffff", 0.5), "#808080")
        self.assertAlmostEqual(theme.contrast("#000000", "#ffffff"), 21.0, places=3)
        self.assertEqual(theme.best_text("#000000"), "#f7f9ff")
        self.assertEqual(theme.best_text("#ffffff"), "#0b0d12")
        self.assertEqual(theme.best_text("#000000", "#ffffff"), "#ffffff")
        self.assertEqual(theme.best_text("#000000", "#111111"), "#f7f9ff")

    def test_font_parsing(self):
        self.assertEqual(
            theme._parse_font("Inter,12,-1,5,400,0,0,0,0,0"),
            ("Inter", 12, False),
        )
        self.assertEqual(
            theme._parse_font("Fira Sans,9,-1,5,700"), ("Fira Sans", 9, True)
        )
        self.assertEqual(theme._parse_font(None), ("Sans", 10, False))
        self.assertEqual(theme._parse_font("Bad,999"), ("Bad", 10, False))

    def test_fallback_themes(self):
        dark = theme.fallback_theme(True)
        light = theme.fallback_theme(False)
        self.assertTrue(dark.dark)
        self.assertFalse(light.dark)
        self.assertEqual(dark.bg, theme.FALLBACK_DARK["bg"])
        self.assertEqual(light.bg, theme.FALLBACK_LIGHT["bg"])
        self.assertEqual(dark.source, "built-in fallback")


class KdeThemeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.config_home = self.root / "config"
        self.data_home = self.root / "data"

        self.scheme_path = self.data_home / "color-schemes" / "Test Scheme.colors"
        self.scheme_path.parent.mkdir(parents=True)
        self.scheme_path.write_text(scheme_text(), encoding="utf-8")

        self.kdeglobals = self.config_home / "kdeglobals"
        self.kdeglobals.parent.mkdir(parents=True)
        self.kdeglobals.write_text(
            "[General]\n"
            "ColorScheme=Test Scheme\n"
            "font=Inter,12,-1,5,400,0,0,0,0,0\n"
            "fixed=JetBrains Mono,10,-1,5,400,0,0,0,0,0\n",
            encoding="utf-8",
        )

        env = mock.patch.dict(
            os.environ,
            {
                "AK820_THEME": "",
                "HOME": str(self.home),
                "XDG_CONFIG_HOME": str(self.config_home),
                "XDG_DATA_HOME": str(self.data_home),
                "XDG_DATA_DIRS": str(self.root / "system-share"),
                "KDE_FULL_SESSION": "true",
            },
        )
        env.start()
        self.addCleanup(env.stop)

        paths = mock.patch.object(
            theme, "_kdeglobals_paths", return_value=[self.kdeglobals]
        )
        paths.start()
        self.addCleanup(paths.stop)

    def test_loads_kde_colours_and_fonts(self):
        loaded = theme.load_system_theme()
        self.assertEqual(loaded.name, "Test Scheme")
        self.assertTrue(loaded.dark)
        self.assertEqual(loaded.bg, "#2a2f41")
        self.assertEqual(loaded.panel, "#1a1b26")
        self.assertEqual(loaded.text, "#c0caf5")
        self.assertEqual(loaded.button, "#3b4261")
        self.assertEqual(loaded.accent, "#7aa2f7")
        self.assertEqual(loaded.success, "#9ece6a")
        self.assertEqual(loaded.warning, "#bb9af7")
        self.assertEqual(loaded.danger, "#f7768e")
        self.assertEqual(loaded.font_family, "Inter")
        self.assertEqual(loaded.font_size, 12)
        self.assertFalse(loaded.font_bold)
        self.assertEqual(loaded.mono_family, "JetBrains Mono")
        self.assertEqual(loaded.mono_size, 10)
        self.assertGreaterEqual(
            theme.contrast(loaded.accent, loaded.accent_text), 3.2
        )
        self.assertIn(str(self.scheme_path), loaded.source)
        self.assertIn("kdeglobals", loaded.source)
        self.assertIn("dark", loaded.summary())

    def test_light_scheme_sets_light_flag(self):
        self.scheme_path.write_text(
            scheme_text(
                window_bg="#f5f5f7",
                view_bg="#ffffff",
                button_bg="#e8e8ec",
                selection_bg="#0060c0",
            ),
            encoding="utf-8",
        )
        loaded = theme.load_system_theme()
        self.assertFalse(loaded.dark)
        self.assertEqual(loaded.bg, "#f5f5f7")
        self.assertEqual(loaded.panel, "#ffffff")

    def test_source_paths_and_signature_track_files(self):
        self.assertEqual(
            theme.source_paths(), [self.kdeglobals, self.scheme_path]
        )
        first = theme.signature()
        self.assertEqual(len(first), 2)

        mtime = self.scheme_path.stat().st_mtime_ns
        self.scheme_path.write_text(
            scheme_text(window_bg="#123456"), encoding="utf-8"
        )
        os.utime(
            self.scheme_path,
            ns=(mtime + 1_000_000_000, mtime + 1_000_000_000),
        )
        self.assertNotEqual(first, theme.signature())

    def test_static_overrides_disable_watching(self):
        for mode in ("dark", "light"):
            with (
                self.subTest(mode=mode),
                mock.patch.dict(os.environ, {"AK820_THEME": mode}),
            ):
                loaded = theme.load_system_theme()
                expected = (
                    theme.FALLBACK_DARK if mode == "dark" else theme.FALLBACK_LIGHT
                )
                self.assertEqual(loaded.bg, expected["bg"])
                self.assertEqual(loaded.dark, mode == "dark")
                self.assertEqual(theme.source_paths(), [])
                self.assertEqual(theme.signature(), ())

    def test_custom_scheme_file_override(self):
        custom = self.root / "Custom.colors"
        custom.write_text(
            scheme_text(
                window_bg="#101820",
                view_bg="#182030",
                button_bg="#202a3a",
                selection_bg="#ff8800",
            ),
            encoding="utf-8",
        )
        with mock.patch.dict(os.environ, {"AK820_THEME": str(custom)}):
            loaded = theme.load_system_theme()
            self.assertEqual(loaded.name, "Custom")
            self.assertEqual(loaded.bg, "#101820")
            self.assertEqual(loaded.panel, "#182030")
            self.assertEqual(loaded.accent, "#ff8800")
            self.assertTrue(loaded.dark)
            self.assertIn("color scheme", loaded.source)
            self.assertEqual(theme.source_paths(), [custom])

    def test_scheme_directory_resolution(self):
        self.assertIn(
            self.scheme_path, theme._scheme_paths("Test Scheme")
        )


def display_available() -> bool:
    try:
        root = tk.Tk()
    except tk.TclError:
        return False
    root.destroy()
    return True


@unittest.skipUnless(display_available(), "Tk display unavailable")
class GuiThemeTest(unittest.TestCase):
    def setUp(self):
        from ak820 import gui

        self.gui = gui
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.scheme_path = Path(self.tmp.name) / "Live.colors"
        self.scheme_path.write_text(
            scheme_text(window_bg="#2a2f41"), encoding="utf-8"
        )

        env = mock.patch.dict(
            os.environ, {"AK820_THEME": str(self.scheme_path)}
        )
        env.start()
        self.addCleanup(env.stop)

        self.app = gui.Ak820App()
        self.addCleanup(self.app.destroy)
        self.app.update()

    def test_live_reload_updates_widgets(self):
        self.assertEqual(self.app.theme.bg, "#2a2f41")
        self.assertEqual(self.app.cget("bg"), "#2a2f41")
        self.assertEqual(self.app.canvas.cget("bg"), self.app.theme.canvas)
        self.assertEqual(self.app.log.cget("bg"), self.app.theme.canvas)

        mtime = self.scheme_path.stat().st_mtime_ns
        self.scheme_path.write_text(
            scheme_text(window_bg="#123456"), encoding="utf-8"
        )
        os.utime(
            self.scheme_path,
            ns=(mtime + 2_000_000_000, mtime + 2_000_000_000),
        )

        self.app._watch_theme()
        self.app.after(600, self.app.quit)
        self.app.mainloop()

        self.assertEqual(self.app.theme.bg, "#123456")
        self.assertEqual(self.app.cget("bg"), "#123456")
        self.assertEqual(self.app.canvas.cget("bg"), self.app.theme.canvas)
        self.assertEqual(self.app.log.cget("bg"), self.app.theme.canvas)
        self.assertEqual(self.gui.ttk.Style(self.app).lookup("TFrame", "background"), "#123456")


if __name__ == "__main__":
    unittest.main()
