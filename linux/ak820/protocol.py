"""AJAZZ AK820 (wired RGB) HID report builder.

Everything in this module was recovered from the official 2023 Windows app
(`AJAZZ AK820 有线RGB Keyboard.exe`, SHA-256
`93316d45e62776bf1099c8c57ecb326fd8eadbde4fefa9a13ad491fc203e3b5b`).

The application sends 17-byte output reports through
``HidD_SetOutputReport``.  Each group of 13 LEDs is written with 12 reports:
two banks (0x22 / 0x44), three colour channels (R/G/B), and two register
pages (7 bytes + 6 bytes).  See ``AK820_REVERSE_ENGINEERING.md`` for the full
derivation and the uncertainty notes.

This module is intentionally dependency-free so the CLI, the Tk GUI and the
browser implementation can share the exact same byte layout.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

VID = 0x0C45
PID = 0x1007

REPORT_ID = 0xFF
REPORT_LEN = 17
GROUP_SIZE = 13
BANKS = (0x22, 0x44)
# Register addresses for the three colour channels.  The second page of each
# channel is the first value + 3 (0xAA->0xAD, 0xAB->0xAE, 0xAC->0xAF).
CHANNEL_CMDS = (0xAA, 0xAB, 0xAC)
CHANNEL_NAMES = ("R", "G", "B")
MAX_CHANNEL = 0xF7  # the official app clamps every component to 247


@dataclass(frozen=True)
class RGB:
    r: int
    g: int
    b: int

    def __iter__(self):
        return iter((self.r, self.g, self.b))

    def __getitem__(self, index: int) -> int:
        return (self.r, self.g, self.b)[index]

    def __len__(self) -> int:
        return 3


BLACK = RGB(0, 0, 0)
WHITE = RGB(255, 255, 255)


def scale_channel(value: int, brightness: int) -> int:
    """Reproduce the official app's scaling.

    The Windows code computes ``(colour * alpha) >> 8`` with 16-bit integer
    math and then clamps the result to ``0xF7``.  ``brightness`` here is the
    same 0..255 alpha value the app stores on each key button.
    """
    value = max(0, min(255, int(value)))
    brightness = max(0, min(255, int(brightness)))
    scaled = (value * brightness) >> 8
    return min(MAX_CHANNEL, scaled)


def _report(bank: int, cmd: int, data: Sequence[int]) -> bytes:
    """Build one 17-byte report.

    Byte 0 is 0xFF.  On Windows/HidD_SetOutputReport this is the report ID of
    the vendor collection; on hidraw the same 17 bytes are written verbatim.
    Bytes 11..16 are padding in the official app (it never initialises them);
    we always send zeros.
    """
    if len(data) > 7:
        raise ValueError("a report carries at most 7 data bytes")
    buf = bytearray(REPORT_LEN)
    buf[0] = REPORT_ID
    buf[1] = bank & 0xFF
    buf[2] = cmd & 0xFF
    buf[3] = 0
    buf[4 : 4 + len(data)] = bytes(data)
    return bytes(buf)


def group_reports(
    leds: Iterable[RGB], brightness: int = 255, banks: Sequence[int] = BANKS
) -> list[bytes]:
    """Return the 12 reports for one group of up to 13 LEDs.

    The report order matches the official function at RVA 0x486f50:
    for each channel R,G,B, for each bank 0x22,0x44: first 7 LEDs, then the
    remaining 6 LEDs.
    """
    group = list(leds)
    if len(group) > GROUP_SIZE:
        raise ValueError(f"a group has at most {GROUP_SIZE} LEDs")
    while len(group) < GROUP_SIZE:
        group.append(BLACK)

    channels = [[scale_channel(c[i], brightness) for c in group] for i in range(3)]
    reports: list[bytes] = []
    for ch, base_cmd in enumerate(CHANNEL_CMDS):
        values = channels[ch]
        for bank in banks:
            reports.append(_report(bank, base_cmd, values[:7]))
            reports.append(_report(bank, base_cmd + 3, values[7:13]))
    return reports


def frame_reports(
    leds: Sequence[RGB],
    brightness: int = 255,
    group_size: int = GROUP_SIZE,
    groups: int | None = None,
) -> list[bytes]:
    """Build all reports for a full frame.

    ``leds`` is indexed by the protocol LED index from the official skin XML
    (``light_0`` .. ``light_115``).  LEDs are sent in ascending index order,
    13 per group.  A final partial group is padded with black.
    """
    if groups is None:
        groups = (len(leds) + group_size - 1) // group_size
    out: list[bytes] = []
    for g in range(groups):
        chunk = list(leds[g * group_size : (g + 1) * group_size])
        out.extend(group_reports(chunk, brightness=brightness))
    return out


def hexdump(reports: Sequence[bytes]) -> str:
    return "\n".join(f"{i:3d}: {r.hex(' ')}" for i, r in enumerate(reports))


if __name__ == "__main__":
    demo = [WHITE] * 13
    reps = group_reports(demo, brightness=255)
    print(hexdump(reps))
    print(f"{len(reps)} reports, {len(reps) * REPORT_LEN} bytes")
