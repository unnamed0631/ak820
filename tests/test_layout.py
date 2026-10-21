"""Layout sanity and source/browser parity checks."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "linux"))

from ak820 import evision, protocol


class LayoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data_path = ROOT / "data" / "layout.json"
        cls.web_path = ROOT / "web" / "layout.json"
        cls.data = json.loads(cls.data_path.read_text(encoding="utf-8"))
        cls.web = json.loads(cls.web_path.read_text(encoding="utf-8"))

    def test_web_copy_matches_canonical_layout(self):
        self.assertEqual(self.web, self.data)

    def test_shape_and_identifiers(self):
        self.assertEqual(len(self.data["keys"]), 82)
        self.assertEqual(self.data["led_count"], 116)
        self.assertEqual(self.data["group_size"], 13)
        self.assertEqual(self.data["group_count"], 9)
        self.assertEqual(self.data["vid"], protocol.VID)
        self.assertEqual(self.data["pid"], protocol.PID)
        self.assertEqual(self.data["v2"]["vid"], evision.VID)
        self.assertEqual(self.data["v2"]["pid"], evision.PID)
        self.assertEqual(self.data["v2"]["map_size"], evision.MAP_SIZE)

    def test_keys_have_valid_geometry_leds_and_slots(self):
        required = {"name", "label", "led", "slot", "x", "y", "w", "h"}
        leds = []
        slots = []
        for key in self.data["keys"]:
            self.assertTrue(required <= set(key), key)
            self.assertGreaterEqual(key["led"], 0)
            self.assertLess(key["led"], self.data["led_count"])
            self.assertGreaterEqual(key["slot"], 0)
            self.assertLess(key["slot"], self.data["v2"]["map_size"])
            self.assertGreater(key["w"], 0)
            self.assertGreater(key["h"], 0)
            leds.append(key["led"])
            slots.append(key["slot"])
        self.assertEqual(len(leds), len(set(leds)))
        self.assertEqual(len(slots), len(set(slots)))

    def test_canvas_matches_expected_board(self):
        self.assertEqual(
            self.data["canvas"],
            {"width": 474, "height": 185, "origin_x": 100, "origin_y": 17},
        )


if __name__ == "__main__":
    unittest.main()
