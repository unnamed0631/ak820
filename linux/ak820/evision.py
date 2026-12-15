"""EVision V2 protocol driver for the AK820 wired RGB (USB 320F:505B).

This is the protocol used by the keyboard that is actually sold as
"AJAZZ AK820 (wired RGB)" / "Evision AK820" (firmware V0103).  The 2023
installer in this repository targets a different 17-byte report revision; see
``protocol.py`` for that one.

Transport: vendor HID collection MI_01, usage page 0xFF1C, usage 0x92,
report ID 4, 64-byte reports.  The keyboard echoes every packet on its input
report, so every command waits for the echo before sending the next one.

The packet layout and command allow-list are cross-checked against the
MIT-licensed evision-rgb project (https://github.com/HaritMT25/evision-rgb),
which verified them on the same hardware.  Only documented, reversible
lighting commands are implemented here.  Keymap, macro, capability and
firmware writes are deliberately absent.
"""

from __future__ import annotations

import os
import select
import time
from dataclasses import dataclass

from . import hidraw

VID = 0x320F
PID = 0x505B
USAGE_PAGE = 0xFF1C
USAGE = 0x92
REPORT_ID = 0x04
PACKET = 64
CHUNK = 0x38  # 56 data bytes per report
MAP_SIZE = 128
COLORSETS = 3

CMD_BEGIN = 0x01
CMD_END = 0x02
CMD_READ_CAPS = 0x03
CMD_READ_CONFIG = 0x05
CMD_WRITE_CONFIG = 0x06
CMD_READ_KEYMAP = 0x07
CMD_READ_CUSTOM = 0x0A
CMD_WRITE_CUSTOM = 0x0B
CMD_DIRECT = 0x12
CMD_DIRECT_END = 0x13
CMD_READ_1B = 0x1B

READ_ONLY = {
    CMD_READ_CAPS,
    CMD_READ_CONFIG,
    CMD_READ_KEYMAP,
    CMD_READ_CUSTOM,
    CMD_READ_1B,
}
ALLOWED_WRITES = {
    CMD_BEGIN,
    CMD_END,
    CMD_WRITE_CONFIG,
    CMD_WRITE_CUSTOM,
    CMD_DIRECT,
    CMD_DIRECT_END,
}
RANGES = {
    CMD_READ_CAPS: ((0, 0x22),),
    CMD_READ_CONFIG: ((0, 0x80),),
    CMD_WRITE_CONFIG: ((0, 0x1D),),
    CMD_READ_KEYMAP: ((0, 3 * MAP_SIZE),),
    CMD_READ_CUSTOM: tuple(
        (0x200 * a, 0x200 * a + 3 * MAP_SIZE) for a in range(COLORSETS)
    ),
    CMD_WRITE_CUSTOM: tuple(
        (0x200 * a, 0x200 * a + 3 * MAP_SIZE) for a in range(COLORSETS)
    ),
    CMD_DIRECT: ((0, 3 * MAP_SIZE),),
    CMD_READ_1B: ((0, 0x80),),
}

MODES = {
    "corrugated": 0x01,
    "cloud": 0x02,
    "serpentine": 0x03,
    "spectrum": 0x04,
    "breath": 0x05,
    "normal": 0x06,
    "reaction": 0x07,
    "ripples": 0x08,
    "traverse": 0x09,
    "stars": 0x0A,
    "flowers": 0x0B,
    "roll": 0x0C,
    "wave": 0x0D,
    "cartoon": 0x0E,
    "rain": 0x0F,
    "scan": 0x10,
    "surmount": 0x11,
    "speed": 0x12,
    "custom": 0x14,
}
MODE_NAMES = {v: k for k, v in MODES.items()}
MODE_ALIASES = {
    "static": 0x06,
    "breathing": 0x05,
    "reactive": 0x07,
    "ripple": 0x08,
    "starlight": 0x0A,
}

# Per-mode controls exposed by the official app (verified in FUN_00415010).
# Direction is a two-way choice whose labels depend on the effect; the protocol
# byte stays 0/1.  Variants reuse the colorset byte at offset 18 and only the
# Surmount effect (0x11) exposes them.  Custom (0x14) uses that byte for colour
# areas, not variants.
DIRECTION_LABELS = {
    0x03: ("Clockwise", "Anticlockwise"),
    0x0C: ("Top to bottom", "Bottom to top"),
    0x12: ("Outside in", "Inside out"),
}
VARIANT_MODES = frozenset({0x11})


def mode_id(mode: str | int) -> int:
    """Resolve a mode name, alias or numeric id to a documented mode id."""
    if isinstance(mode, str):
        key = mode.lower().replace(" ", "_")
        if key not in MODES and key not in MODE_ALIASES:
            raise ValueError(f"unknown mode {mode!r}")
        mode = MODES.get(key, MODE_ALIASES.get(key))
    value = int(mode)
    if value not in MODE_NAMES:
        raise ValueError(f"mode {mode!r} is not a documented lighting mode")
    return value


def direction_labels(mode: str | int) -> tuple[str, str] | None:
    return DIRECTION_LABELS.get(mode_id(mode))


def supports_direction(mode: str | int) -> bool:
    return mode_id(mode) in DIRECTION_LABELS


def supports_variant(mode: str | int) -> bool:
    return mode_id(mode) in VARIANT_MODES


def direction_value(mode: str | int, label: str) -> int:
    labels = direction_labels(mode)
    if labels is None:
        return 0
    try:
        return labels.index(label)
    except ValueError:
        return 0


CONFIG_LEN = 0x1D
O_PROFILE, O_MODE, O_BRIGHT, O_SPEED, O_DIR, O_RANDOM, O_RGB, O_COLORSET = (
    0,
    1,
    2,
    3,
    4,
    5,
    6,
    18,
)
MAX_BRIGHTNESS = 4
MAX_SPEED = 4


class ProtocolError(RuntimeError):
    pass


def checksum(buf: bytes | bytearray) -> int:
    return sum(buf[3:PACKET]) & 0xFFFF


def build(cmd: int, length: int = 0, offset: int = 0, data: bytes = b"") -> bytes:
    if len(data) > CHUNK:
        raise ValueError("data too long for one packet")
    buf = bytearray(PACKET)
    buf[0] = REPORT_ID
    buf[3] = cmd & 0xFF
    buf[4] = length & 0xFF
    buf[5] = offset & 0xFF
    buf[6] = (offset >> 8) & 0xFF
    buf[8 : 8 + len(data)] = data
    c = checksum(buf)
    buf[1], buf[2] = c & 0xFF, c >> 8
    return bytes(buf)


def parse_color(value) -> tuple[int, int, int]:
    if isinstance(value, str):
        value = value.strip().lstrip("#")
        if len(value) != 6:
            raise ValueError("expected RRGGBB")
        return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    r, g, b = value
    return int(r) & 255, int(g) & 255, int(b) & 255


def frame_from_slots(
    colors: dict[int, tuple[int, int, int]], default=(0, 0, 0)
) -> bytes:
    buf = bytearray(bytes(parse_color(default)) * MAP_SIZE)
    for slot, colour in colors.items():
        if not 0 <= slot < MAP_SIZE:
            raise ValueError(f"slot {slot} outside 0..{MAP_SIZE - 1}")
        buf[slot * 3 : slot * 3 + 3] = bytes(parse_color(colour))
    return bytes(buf)


@dataclass
class Info:
    mode: str
    mode_id: int
    brightness: int
    speed: int
    direction: int
    random: bool
    color: str
    colorset: int
    raw: bytes


class V2Device:
    def __init__(self, path: str):
        self.path = path
        self.fd = hidraw.open_device(path)
        os.set_blocking(self.fd, False)

    def close(self) -> None:
        try:
            os.close(self.fd)
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---------------------------------------------------------- transport
    def _drain(self) -> None:
        for _ in range(256):
            r, _, _ = select.select([self.fd], [], [], 0)
            if not r:
                return
            try:
                if not os.read(self.fd, 256):
                    return
            except BlockingIOError:
                return
            except OSError:
                return

    def _read_echo(self, pkt: bytes, timeout: float) -> bytes | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = max(0.0, deadline - time.monotonic())
            r, _, _ = select.select([self.fd], [], [], remaining)
            if not r:
                break
            try:
                raw = os.read(self.fd, 256)
            except BlockingIOError:
                continue
            if len(raw) < 8:
                continue
            resp = bytes(raw[:PACKET]).ljust(PACKET, b"\x00")
            if resp[0] != REPORT_ID:
                continue
            if resp[1:4] != pkt[1:4] or resp[5:7] != pkt[5:7]:
                continue
            if resp[7] not in (0x00,):
                raise ProtocolError(
                    f"device status 0x{resp[7]:02x} for cmd 0x{pkt[3]:02x}"
                )
            return resp
        return None

    def query(
        self,
        cmd: int,
        length: int = 0,
        offset: int = 0,
        data: bytes = b"",
        timeout: float = 0.5,
        retries: int = 2,
    ) -> bytes:
        if cmd not in READ_ONLY | ALLOWED_WRITES:
            raise ProtocolError(f"command 0x{cmd:02x} is not on the allow-list")
        if not any(
            lo <= offset and offset + max(length, len(data)) <= hi
            for lo, hi in RANGES.get(cmd, ((0, 0),))
        ):
            raise ProtocolError(
                f"cmd 0x{cmd:02x} at 0x{offset:x}+{length} is outside the documented range"
            )
        pkt = build(cmd, length, offset, data)
        for _ in range(retries + 1):
            self._drain()
            try:
                n = os.write(self.fd, pkt)
            except OSError as exc:
                raise ProtocolError(f"write failed: {exc}") from exc
            if n != len(pkt):
                raise ProtocolError(f"short write {n}/{len(pkt)}")
            resp = self._read_echo(pkt, timeout)
            if resp is not None:
                return resp
        raise ProtocolError(f"no reply to cmd 0x{cmd:02x}")

    def read_block(self, cmd: int, total: int, offset: int = 0) -> bytes:
        out = bytearray()
        while len(out) < total:
            n = min(CHUNK, total - len(out))
            out += self.query(cmd, n, offset + len(out))[8 : 8 + n]
        return bytes(out)

    def write_block(self, cmd: int, data: bytes, offset: int = 0) -> None:
        for i in range(0, len(data), CHUNK):
            part = data[i : i + CHUNK]
            self.query(cmd, len(part), offset + i, part)

    # -------------------------------------------------------------- reads
    def capabilities(self) -> bytes:
        return self.query(CMD_READ_CAPS, 0x22)[8:]

    def read_config(self, length: int = CONFIG_LEN) -> bytes:
        return self.read_block(CMD_READ_CONFIG, length)

    def read_custom(self, colorset: int = 0) -> bytes:
        if not 0 <= colorset < COLORSETS:
            raise ValueError("colorset 0..2")
        return self.read_block(CMD_READ_CUSTOM, 3 * MAP_SIZE, 512 * colorset)

    def read_keymap(self) -> bytes:
        return self.read_block(CMD_READ_KEYMAP, 3 * MAP_SIZE)

    def info(self) -> Info:
        cfg = self.read_config(CONFIG_LEN)
        red, green, blue = cfg[O_RGB : O_RGB + 3]
        return Info(
            mode=MODE_NAMES.get(cfg[O_MODE], f"0x{cfg[O_MODE]:02x}"),
            mode_id=cfg[O_MODE],
            brightness=cfg[O_BRIGHT],
            speed=cfg[O_SPEED],
            direction=cfg[O_DIR],
            random=bool(cfg[O_RANDOM]),
            color=f"{red:02x}{green:02x}{blue:02x}",
            colorset=cfg[O_COLORSET],
            raw=cfg,
        )

    # ------------------------------------------------------------- writes
    def _apply_fields(self, cfg: bytearray, **fields) -> bytearray:
        if fields.get("mode") is not None:
            cfg[O_MODE] = mode_id(fields["mode"])
        if fields.get("brightness") is not None:
            value = int(fields["brightness"])
            if not 0 <= value <= MAX_BRIGHTNESS:
                raise ValueError(
                    f"brightness 0..{MAX_BRIGHTNESS} (5 turns the LEDs off)"
                )
            cfg[O_BRIGHT] = value
        if fields.get("speed") is not None:
            value = int(fields["speed"])
            if not 0 <= value <= MAX_SPEED:
                raise ValueError(f"speed 0..{MAX_SPEED}")
            cfg[O_SPEED] = value
        if fields.get("direction") is not None:
            cfg[O_DIR] = int(fields["direction"]) & 0xFF
        if fields.get("random") is not None:
            cfg[O_RANDOM] = 1 if fields["random"] else 0
        if fields.get("color") is not None:
            cfg[O_RGB : O_RGB + 3] = bytes(parse_color(fields["color"]))
        if fields.get("variant") is not None:
            value = int(fields["variant"])
            if not 0 <= value <= 3:
                raise ValueError("variant 0..3")
            cfg[O_COLORSET] = value
        cfg[O_PROFILE] = 0
        return cfg

    def set_effect(self, **fields) -> Info:
        cfg = bytearray(self.read_config(CONFIG_LEN))
        self._apply_fields(cfg, **fields)
        self.query(CMD_BEGIN)
        self.write_block(CMD_WRITE_CONFIG, bytes(cfg), 0)
        self.query(CMD_END)
        back = self.read_config(CONFIG_LEN)
        if back != bytes(cfg):
            raise ProtocolError(
                f"config readback mismatch: wrote {bytes(cfg).hex()} read {back.hex()}"
            )
        return self.info()

    def set_custom(self, frame: bytes, colorset: int = 0) -> None:
        """Store 128 RGB triples and switch the keyboard to custom mode.

        This writes the same 384-byte area the official app writes.  It is
        persistent (survives unplugging and app exit).
        """
        if len(frame) != 3 * MAP_SIZE:
            raise ValueError("frame must be 384 bytes")
        if not 0 <= colorset < COLORSETS:
            raise ValueError("colorset 0..2")
        cfg = bytearray(self.read_config(CONFIG_LEN))
        self._apply_fields(cfg, mode="custom")
        cfg[O_COLORSET] = 0  # the firmware displays area 0 regardless
        self.query(CMD_BEGIN)
        self.write_block(CMD_WRITE_CONFIG, bytes(cfg), 0)
        self.write_block(CMD_WRITE_CUSTOM, frame, 0)
        self.query(CMD_END)
        if self.read_config(CONFIG_LEN) != bytes(cfg):
            raise ProtocolError("config readback mismatch after custom write")
        if self.read_custom(0) != frame:
            raise ProtocolError("custom colour readback mismatch")

    def stream_frame(self, frame: bytes) -> None:
        if len(frame) != 3 * MAP_SIZE:
            raise ValueError("frame must be 384 bytes")
        self.write_block(CMD_DIRECT, frame)

    def stream_end(self) -> None:
        self.query(CMD_DIRECT_END)


def find_v2_devices(
    devices: list[hidraw.HidrawDevice] | None = None,
) -> list[hidraw.HidrawDevice]:
    devices = hidraw.list_devices() if devices is None else devices
    return [d for d in devices if d.matches_evision_v2]


if __name__ == "__main__":
    print("V2 devices:")
    for d in find_v2_devices():
        print(" ", d.summary())
    print("sample packet:", build(CMD_READ_CAPS, 0x22).hex(" "))
