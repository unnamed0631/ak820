"""The desktop app hides its controls when no keyboard is present."""

from __future__ import annotations

import sys
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "linux"))

from ak820 import hidraw


def display_available() -> bool:
    try:
        root = tk.Tk()
    except tk.TclError:
        return False
    root.destroy()
    return True


def fake_v2() -> hidraw.HidrawDevice:
    return hidraw.HidrawDevice(
        path="/dev/null",
        vid=0x320F,
        pid=0x505B,
        name="Evision AK820",
        outputs=[
            hidraw.OutputReport(
                report_id=4,
                payload_bytes=63,
                total_bytes=64,
                report_size=8,
                report_count=63,
                usage_page=0xFF1C,
                usage=0x92,
            )
        ],
    )


@unittest.skipUnless(display_available(), "Tk display unavailable")
class EmptyStateTest(unittest.TestCase):
    def setUp(self):
        from ak820 import gui

        self.gui = gui
        self.patch = mock.patch.object(gui.backends, "candidates", return_value=[])
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.app = gui.Ak820App()
        self.addCleanup(self.app.on_close)
        self.app.update()

    def test_empty_state_is_the_only_visible_content(self):
        self.assertTrue(self.app._empty_visible)
        self.assertFalse(self.app.content.winfo_ismapped())
        self.assertTrue(self.app.empty_state.winfo_ismapped())
        self.assertIn("No AK820 detected", self.app.empty_state.winfo_children()[0].winfo_children()[0].cget("text"))

    def test_refresh_switches_to_controls(self):
        fake = fake_v2()
        with mock.patch.object(self.gui.backends, "candidates", return_value=[fake]):
            self.app.refresh_devices()
        self.app.update()
        self.assertFalse(self.app._empty_visible)
        self.assertTrue(self.app.content.winfo_ismapped())
        self.assertFalse(self.app.empty_state.winfo_ismapped())

    def test_screen_interval_control_toggles_with_the_effect(self):
        self.app.effect_var.set("screen")
        self.app._update_effect_note()
        self.assertTrue(self.app.screen_row.winfo_manager())
        self.app.effect_var.set("static")
        self.app._update_effect_note()
        self.assertFalse(self.app.screen_row.winfo_manager())

    def test_firmware_apply_sends_only_capability_fields(self):
        class FakeDev:
            def __init__(self):
                self.calls = []

            def set_effect(self, **fields):
                self.calls.append(fields)
                return SimpleNamespace(
                    mode=fields["mode"],
                    brightness=fields["brightness"],
                    speed=fields["speed"],
                    direction=fields.get("direction", 0),
                    color=fields["color"],
                )

        backend = SimpleNamespace(kind="v2", dev=FakeDev())
        self.app._ensure_backend = lambda: backend
        self.app.hw_bright_var.set(3)
        self.app.hw_speed_var.set(2)

        self.app.hw_mode_var.set("wave")
        self.app.apply_hw_effect()
        self.assertNotIn("direction", backend.dev.calls[-1])
        self.assertNotIn("variant", backend.dev.calls[-1])

        self.app.hw_mode_var.set("serpentine")
        self.app.hw_dir_var.set("Anticlockwise")
        self.app.hw_variant_var.set(2)
        self.app.apply_hw_effect()
        self.assertEqual(backend.dev.calls[-1]["direction"], 1)
        self.assertNotIn("variant", backend.dev.calls[-1])

        self.app.hw_mode_var.set("surmount")
        self.app.hw_variant_var.set(3)
        self.app.apply_hw_effect()
        self.assertEqual(backend.dev.calls[-1]["variant"], 3)
        self.assertNotIn("direction", backend.dev.calls[-1])


if __name__ == "__main__":
    unittest.main()
