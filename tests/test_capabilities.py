"""Firmware-effect capability metadata and live-stream limits."""

from __future__ import annotations

import argparse
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "linux"))

from ak820 import __main__ as cli
from ak820 import evision, gui


class ModeCapabilityTest(unittest.TestCase):
    def test_mode_names_aliases_and_ids(self):
        self.assertEqual(evision.mode_id("normal"), 0x06)
        self.assertEqual(evision.mode_id("static"), 0x06)
        self.assertEqual(evision.mode_id("ripple"), 0x08)
        self.assertEqual(evision.mode_id(0x14), 0x14)
        with self.assertRaises(ValueError):
            evision.mode_id("no-such-effect")
        with self.assertRaises(ValueError):
            evision.mode_id(0x13)

    def test_direction_only_for_three_modes(self):
        self.assertEqual(
            evision.direction_labels("serpentine"),
            ("Clockwise", "Anticlockwise"),
        )
        self.assertEqual(
            evision.direction_labels("roll"), ("Down to up", "Up to down")
        )
        self.assertEqual(
            evision.direction_labels("speed"), ("Outside in", "Inside out")
        )
        for mode in ("normal", "wave", "surmount", "custom", "rainbow"):
            if mode == "rainbow":
                with self.assertRaises(ValueError):
                    evision.supports_direction(mode)
            else:
                self.assertFalse(evision.supports_direction(mode), mode)
                self.assertIsNone(evision.direction_labels(mode), mode)

    def test_variant_only_for_surmount(self):
        self.assertTrue(evision.supports_variant("surmount"))
        for mode in ("normal", "custom", "serpentine", "roll", "speed"):
            self.assertFalse(evision.supports_variant(mode), mode)

    def test_direction_labels_map_back_to_protocol_values(self):
        for mode in ("serpentine", "roll", "speed"):
            labels = evision.direction_labels(mode)
            self.assertEqual(evision.direction_value(mode, labels[0]), 0)
            self.assertEqual(evision.direction_value(mode, labels[1]), 1)
        self.assertEqual(evision.direction_value("normal", "anything"), 0)


class FpsLimitTest(unittest.TestCase):
    def test_clamp(self):
        self.assertEqual(gui.clamp_fps(-4), 1)
        self.assertEqual(gui.clamp_fps(0), 1)
        self.assertEqual(gui.clamp_fps(1), 1)
        self.assertEqual(gui.clamp_fps(30), 30)
        self.assertEqual(gui.clamp_fps(99), 30)
        self.assertEqual(gui.clamp_fps("12"), 12)
        self.assertEqual(gui.clamp_fps("bad"), 15)

    def test_screen_interval_range(self):
        self.assertAlmostEqual(gui.clamp_screen_interval(0), 0.1)
        self.assertAlmostEqual(gui.clamp_screen_interval(0.1), 0.1)
        self.assertAlmostEqual(gui.clamp_screen_interval(0.35), 0.35)
        self.assertAlmostEqual(gui.clamp_screen_interval(1.0), 1.0)
        self.assertAlmostEqual(gui.clamp_screen_interval(9), 9.0)
        self.assertAlmostEqual(gui.clamp_screen_interval(99), 10.0)
        self.assertAlmostEqual(gui.clamp_screen_interval("bad"), 1.0)

    def test_cli_screen_interval_range(self):
        self.assertEqual(cli.parse_screen_interval("10"), 10.0)
        self.assertEqual(cli.parse_screen_interval("0.1"), 0.1)
        with self.assertRaises(argparse.ArgumentTypeError):
            cli.parse_screen_interval("10.1")


if __name__ == "__main__":
    unittest.main()
