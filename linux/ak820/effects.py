"""Small software effect engine for the AK820.

The official Windows application renders lighting effects on the host and
streams per-key colours; the keyboard itself is a dumb RGB surface.  This
module reproduces a useful subset (static, rainbow, wave, breathe, scan,
screen, off) with the same per-LED indexing.  ``screen`` samples the desktop
through :mod:`ak820.screen` and maps it onto the key positions.
"""

from __future__ import annotations

import colorsys
import math
from collections.abc import Mapping, Sequence

from . import screen
from .protocol import BLACK, RGB

EFFECTS = ("static", "rainbow", "wave", "breathe", "scan", "screen", "off")


def _clamp(v: float) -> int:
    return max(0, min(255, int(v)))


def hsv(h: float, s: float, v: float) -> RGB:
    r, g, b = colorsys.hsv_to_rgb((h % 360.0) / 360.0, s, v)
    return RGB(_clamp(r * 255), _clamp(g * 255), _clamp(b * 255))


def effect_leds(
    effect: str,
    t: float,
    base: Mapping[int, RGB] | Sequence[RGB],
    led_count: int,
    keys: Sequence[dict],
    speed: float = 1.0,
    screen_interval: float = screen.DEFAULT_MAX_AGE,
) -> list[RGB]:
    """Return one RGB value per protocol LED index.

    ``t`` is seconds since the effect started.  ``base`` is either a mapping
    from LED index to colour or a sequence indexed by LED index.
    """
    if isinstance(base, Mapping):
        get = lambda i: base.get(i, BLACK)
    else:
        get = lambda i: base[i] if i < len(base) else BLACK

    if effect == "off":
        return [BLACK] * led_count
    if effect == "static":
        return [get(i) for i in range(led_count)]
    if effect == "screen":
        return screen.screen_leds(
            t, base, led_count, keys, speed=speed, max_age=screen_interval
        )

    # Normalised key positions for spatial effects.
    max_x = max((k["x"] + k["w"] for k in keys), default=1) or 1
    max_y = max((k["y"] + k["h"] for k in keys), default=1) or 1
    pos = {k["led"]: (k["x"] / max_x, k["y"] / max_y) for k in keys}

    out: list[RGB] = []
    if effect == "rainbow":
        phase = t * 60.0 * speed
        for i in range(led_count):
            out.append(hsv(i * 360.0 / max(1, led_count) + phase, 1.0, 1.0))
        return out
    if effect == "wave":
        phase = t * 2.0 * speed
        for i in range(led_count):
            x, y = pos.get(i, (0.0, 0.0))
            v = 0.35 + 0.65 * (
                0.5 + 0.5 * math.sin((x * 2.0 + y) * math.pi * 2 - phase)
            )
            out.append(hsv((x * 240.0 + t * 30.0 * speed) % 360.0, 1.0, v))
        return out
    if effect == "breathe":
        v = 0.15 + 0.85 * (0.5 + 0.5 * math.sin(t * 2.0 * speed))
        for i in range(led_count):
            c = get(i)
            out.append(RGB(_clamp(c.r * v), _clamp(c.g * v), _clamp(c.b * v)))
        return out
    if effect == "scan":
        # A soft bar travelling left-to-right; keys outside the bar are dim.
        head = (t * 0.45 * speed) % 1.2 - 0.1
        for i in range(led_count):
            x, _ = pos.get(i, (0.5, 0.5))
            dist = abs(x - head)
            v = max(0.0, 1.0 - dist / 0.18)
            out.append(hsv(200.0 + 60.0 * v, 1.0, v))
        return out
    # Unknown effect: behave like static.
    return [get(i) for i in range(led_count)]
