"""Backend abstraction for the two AK820 lighting protocols."""

from __future__ import annotations

from collections.abc import Sequence

from . import evision, hidraw
from .protocol import RGB, frame_reports, scale_channel


class LegacyBackend:
    """The 17-byte output-report protocol recovered from the 2023 installer."""

    kind = "legacy"
    label = "17-byte output reports (2023 installer protocol)"

    def __init__(self, path: str):
        self.path = path
        self.fd = hidraw.open_device(path)

    def send_frame(self, leds: Sequence[RGB], brightness: int) -> None:
        hidraw.write_reports(self.fd, frame_reports(leds, brightness=brightness))

    def close(self) -> None:
        import os

        try:
            os.close(self.fd)
        except OSError:
            pass


class V2Backend:
    """EVision V2 64-byte vendor reports (320F:505B, verified hardware)."""

    kind = "v2"
    label = "EVision V2 64-byte vendor reports (320F:505B)"

    def __init__(self, path: str):
        self.path = path
        self.dev = evision.V2Device(path)

    def slot_frame(
        self, leds: Sequence[RGB], keys: Sequence[dict], brightness: int = 255
    ) -> bytes:
        frame = bytearray(3 * evision.MAP_SIZE)
        for key in keys:
            colour = leds[key["led"]]
            slot = key["slot"]
            frame[slot * 3 : slot * 3 + 3] = bytes(
                scale_channel(c, brightness) for c in (colour.r, colour.g, colour.b)
            )
        return bytes(frame)

    def send_frame(
        self, leds: Sequence[RGB], brightness: int, keys: Sequence[dict]
    ) -> None:
        self.dev.stream_frame(self.slot_frame(leds, keys, brightness))

    def send_persistent(self, leds: Sequence[RGB], keys: Sequence[dict]) -> None:
        self.dev.set_custom(self.slot_frame(leds, keys, 255))

    def end_stream(self) -> None:
        self.dev.stream_end()

    def close(self) -> None:
        self.dev.close()


def open_backend(device: hidraw.HidrawDevice):
    if device.matches_evision_v2 or (
        (device.vid, device.pid) == (evision.VID, evision.PID)
        and device.descriptor_error
        and not device.outputs
    ):
        return V2Backend(device.path)
    if device.matches_ak820 and device.has_17_byte_output:
        return LegacyBackend(device.path)
    raise RuntimeError(
        f"{device.path} is not a recognised AK820 lighting interface "
        f"({device.vid:04x}:{device.pid:04x}, {len(device.outputs)} output reports)"
    )


def candidates(
    devices: list[hidraw.HidrawDevice] | None = None,
) -> list[hidraw.HidrawDevice]:
    devices = hidraw.list_devices() if devices is None else devices
    out = []
    for dev in devices:
        if (
            dev.matches_evision_v2
            or (dev.matches_ak820 and dev.has_17_byte_output)
            or (
                (dev.vid, dev.pid) == (evision.VID, evision.PID)
                and dev.descriptor_error
                and not dev.outputs
            )
        ):
            out.append(dev)
    return out
