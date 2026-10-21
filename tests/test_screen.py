"""Screen-effect sampling and KWin raw-image decoding."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "linux"))

from ak820 import screen
from ak820.protocol import BLACK, RGB

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None


@unittest.skipUnless(Image is not None, "Pillow unavailable")
class QImageDecodeTest(unittest.TestCase):
    def test_rgba8888_with_stride(self):
        data = bytes(
            [
                255, 0, 0, 255,
                0, 255, 0, 255,
                0, 0, 255, 255,
                255, 255, 255, 255,
            ]
        )
        image = screen.image_from_qimage(
            {"width": 2, "height": 2, "stride": 8, "format": 16}, data
        )
        self.assertEqual(image.size, (2, 2))
        self.assertEqual(image.getpixel((0, 0)), (255, 0, 0))
        self.assertEqual(image.getpixel((1, 0)), (0, 255, 0))
        self.assertEqual(image.getpixel((0, 1)), (0, 0, 255))
        self.assertEqual(image.getpixel((1, 1)), (255, 255, 255))

    def test_bgra8888(self):
        data = bytes([255, 0, 0, 255, 0, 0, 255, 255])
        image = screen.image_from_qimage(
            {"width": 2, "height": 1, "stride": 8, "format": 18}, data
        )
        self.assertEqual(image.getpixel((0, 0)), (0, 0, 255))
        self.assertEqual(image.getpixel((1, 0)), (255, 0, 0))

    def test_gdbus_metadata_is_parsed(self):
        meta = screen._parse_kwin_metadata(
            "({'format': <uint32 16>, 'height': <uint32 1080>, "
            "'scale': <1.0>, 'stride': <uint32 7680>, "
            "'type': <'raw'>, 'width': <uint32 1920>},)"
        )
        self.assertEqual(meta["format"], 16)
        self.assertEqual(meta["width"], 1920)
        self.assertEqual(meta["height"], 1080)
        self.assertEqual(meta["stride"], 7680)
        self.assertEqual(meta["type"], "raw")

    def test_bad_payload_is_rejected(self):
        with self.assertRaises(screen.ScreenCaptureError):
            screen.image_from_qimage(
                {"width": 4, "height": 4, "stride": 16, "format": 16}, b"\x00" * 8
            )
        with self.assertRaises(screen.ScreenCaptureError):
            screen.image_from_qimage(
                {"width": 1, "height": 1, "stride": 4, "format": 999}, b"\x00" * 4
            )


@unittest.skipUnless(Image is not None, "Pillow unavailable")
class ScreenMappingTest(unittest.TestCase):
    def setUp(self):
        image = Image.new("RGB", (96, 54))
        px = image.load()
        for y in range(54):
            for x in range(96):
                if x < 48 and y < 27:
                    colour = (255, 0, 0)
                elif x >= 48 and y < 27:
                    colour = (0, 255, 0)
                elif x < 48:
                    colour = (0, 0, 255)
                else:
                    colour = (255, 255, 255)
                px[x, y] = colour
        self.image = image
        self.keys = [
            {"led": 0, "x": 0, "y": 0, "w": 10, "h": 10},
            {"led": 1, "x": 100, "y": 0, "w": 10, "h": 10},
            {"led": 2, "x": 0, "y": 100, "w": 10, "h": 10},
            {"led": 3, "x": 100, "y": 100, "w": 10, "h": 10},
        ]

    def test_corners_map_to_screen_corners(self):
        colours = screen.colors_from_image(self.image, self.keys, 4)
        self.assertGreater(colours[0].r, colours[0].g)
        self.assertGreater(colours[0].r, colours[0].b)
        self.assertGreater(colours[1].g, colours[1].r)
        self.assertGreater(colours[1].g, colours[1].b)
        self.assertGreater(colours[2].b, colours[2].r)
        self.assertGreater(colours[2].b, colours[2].g)
        self.assertGreater(colours[3].r, 200)
        self.assertGreater(colours[3].g, 200)
        self.assertGreater(colours[3].b, 200)

    def test_unmapped_leds_keep_the_base_colour(self):
        base = {4: RGB(1, 2, 3)}
        colours = screen.colors_from_image(self.image, self.keys, 5, base)
        self.assertEqual(colours[4], RGB(1, 2, 3))
        self.assertEqual(colours[0], screen.colors_from_image(
            self.image, self.keys, 5, base
        )[0])

    def test_invalid_image(self):
        with self.assertRaises(screen.ScreenCaptureError):
            screen.colors_from_image(Image.new("RGB", (0, 0)), self.keys, 4)

    def test_screen_effect_falls_back_without_capture(self):
        base = {0: RGB(10, 20, 30)}
        screen.reset()
        with mock.patch.object(
            screen,
            "capture",
            side_effect=screen.ScreenCaptureError("offline"),
        ):
            colours = screen.screen_leds(0.0, base, 2, self.keys[:1])
        self.assertEqual(colours, [RGB(10, 20, 30), BLACK])
        screen.reset()

    def test_background_sampler_starts_and_stops(self):
        screen.stop_sampler()
        image = Image.new("RGB", (96, 54))
        with mock.patch.object(screen, "capture", return_value=image):
            screen.configure_sampler(True, 0.1)
            time.sleep(0.05)
            self.assertTrue(screen.sampler_active())
            screen.stop_sampler()
        self.assertFalse(screen.sampler_active())

    def test_new_capture_fades_instead_of_jumping(self):
        screen.reset()
        black = RGB(0, 0, 0)
        red = RGB(200, 0, 0)
        image = Image.new("RGB", (1, 1))
        with (
            mock.patch.object(screen, "capture", return_value=image),
            mock.patch.object(
                screen,
                "colors_from_image",
                side_effect=[[black], [red], [red], [red]],
            ),
        ):
            first = screen.screen_leds(0.0, {0: BLACK}, 1, self.keys[:1], max_age=1.0)
            changed = screen.screen_leds(0.1, {0: BLACK}, 1, self.keys[:1], max_age=1.0)
            middle = screen.screen_leds(0.6, {0: BLACK}, 1, self.keys[:1], max_age=1.0)
            done = screen.screen_leds(1.1, {0: BLACK}, 1, self.keys[:1], max_age=1.0)
        self.assertEqual(first, [black])
        self.assertEqual(changed, [black])
        self.assertGreater(middle[0].r, 0)
        self.assertLess(middle[0].r, 200)
        self.assertEqual(done, [red])
        screen.reset()


if __name__ == "__main__":
    unittest.main()
