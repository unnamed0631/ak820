"""Linux hidraw backend for the AJAZZ AK820.

No third-party dependencies: enumerates ``/dev/hidraw*``, reads the HID report
descriptor through the kernel ioctls, and writes the 17-byte output reports
that the official Windows application sends.

Permissions: reading/writing hidraw nodes normally requires root or a udev
rule.  See ``linux/60-ak820.rules`` in this repository.
"""

from __future__ import annotations

import fcntl
import glob
import os
import struct
from dataclasses import dataclass, field
from pathlib import Path

# _IOR('H', 0x03, struct hidraw_devinfo)  (3 x int = 12 bytes)
HIDIOCGRAWINFO = 0x80084803
# _IOR('H', 0x01, int)
HIDIOCGRDESCSIZE = 0x80044801
# _IOR('H', 0x02, struct hidraw_report_descriptor) = 4 + 4096 bytes
HIDIOCGRDESC = 0x90044802
HID_MAX_DESCRIPTOR_SIZE = 4096

DEFAULT_VID = 0x0C45
DEFAULT_PID = 0x1007
VENDOR_USAGE_PAGES = {0xFF00, 0xFF01, 0xFF02, 0xFF60, 0xFF61}


@dataclass(frozen=True)
class OutputReport:
    report_id: int
    payload_bytes: int
    total_bytes: int
    report_size: int
    report_count: int
    usage_page: int
    usage: int | None = None


@dataclass
class HidrawDevice:
    path: str
    vid: int
    pid: int
    name: str = ""
    bus: int = 0
    outputs: list[OutputReport] = field(default_factory=list)
    descriptor_error: str | None = None

    @property
    def matches_ak820(self) -> bool:
        return self.vid == DEFAULT_VID and self.pid == DEFAULT_PID

    @property
    def has_17_byte_output(self) -> bool:
        return any(r.total_bytes == 17 for r in self.outputs)

    @property
    def has_idff_output(self) -> bool:
        return any(r.report_id == 0xFF and r.total_bytes == 17 for r in self.outputs)

    @property
    def matches_evision_v2(self) -> bool:
        return (
            self.vid == 0x320F
            and self.pid == 0x505B
            and any(
                r.usage_page == 0xFF1C
                and r.usage == 0x92
                and r.report_id == 4
                and r.total_bytes == 64
                for r in self.outputs
            )
        )

    def summary(self) -> str:
        outs = (
            ", ".join(
                f"id=0x{r.report_id:02x} {r.payload_bytes}B"
                + (
                    f" up=0x{r.usage_page:04x}/0x{r.usage:02x}"
                    if r.usage is not None
                    else ""
                )
                for r in self.outputs
            )
            or "no output reports"
        )
        return f"{self.path}  {self.vid:04x}:{self.pid:04x}  {self.name or '(unnamed)'}  [{outs}]"


def _ioctl_int(fd: int, request: int) -> int:
    buf = bytearray(4)
    fcntl.ioctl(fd, request, buf, True)
    return struct.unpack("<I", buf)[0]


def _read_descriptor(fd: int) -> bytes:
    size = _ioctl_int(fd, HIDIOCGRDESCSIZE)
    if size <= 0 or size > HID_MAX_DESCRIPTOR_SIZE:
        raise OSError(f"unexpected HID descriptor size {size}")
    # The kernel rejects HIDIOCGRDESC when the size field is larger than the
    # actual descriptor (and 4096 is rejected even though it is the array
    # size).  Ask for the exact size first, then allocate exactly that.
    buf = bytearray(4 + size)
    struct.pack_into("<I", buf, 0, size)
    fcntl.ioctl(fd, HIDIOCGRDESC, buf, True)
    actual = struct.unpack_from("<I", buf, 0)[0]
    if actual > size:
        raise OSError(f"HID descriptor grew from {size} to {actual}")
    return bytes(buf[4 : 4 + actual])


def _read_info(fd: int) -> tuple[int, int, int]:
    # struct hidraw_devinfo { __u32 bustype; __s16 vendor; __s16 product; }
    # is 8 bytes, not 12.  Using <III on 12 bytes reads vendor+product as one
    # dword and silently produces a bogus 0xPPVVPPVV VID.
    buf = bytearray(8)
    fcntl.ioctl(fd, HIDIOCGRAWINFO, buf, True)
    bus, vendor, product = struct.unpack("<IHH", buf)
    return bus, vendor, product


def _sysfs_name(path: str) -> tuple[str, int, int]:
    node = Path(path).name
    uevent = Path("/sys/class/hidraw") / node / "device/uevent"
    name = ""
    vid = pid = 0
    try:
        for line in uevent.read_text(errors="replace").splitlines():
            if line.startswith("HID_NAME="):
                name = line.split("=", 1)[1]
            elif line.startswith("HID_ID="):
                parts = line.split("=", 1)[1].split(":")
                if len(parts) == 3:
                    vid = int(parts[1], 16)
                    pid = int(parts[2], 16)
    except OSError:
        pass
    return name, vid, pid


def parse_report_descriptor(desc: bytes) -> list[OutputReport]:
    """Parse main Output items out of a HID report descriptor.

    Only the fields needed to choose the vendor collection are retained:
    report ID, report size/count, usage page and the resulting byte lengths.
    """
    g = {"usage_page": 0, "report_size": 0, "report_count": 0, "report_id": 0}
    stack: list[dict] = []
    local_usages: list[tuple[int, int | None]] = []
    collections: list[tuple[int, int | None]] = []
    usage_min = usage_max = None
    outputs: list[OutputReport] = []
    i = 0
    while i < len(desc):
        prefix = desc[i]
        i += 1
        if prefix == 0xFE:  # long item
            if i + 2 > len(desc):
                break
            size = desc[i]
            i += 2 + size
            continue
        size = (0, 1, 2, 4)[prefix & 0x03]
        itype = (prefix >> 2) & 0x03
        tag = (prefix >> 4) & 0x0F
        if i + size > len(desc):
            break
        value = int.from_bytes(desc[i : i + size], "little") if size else 0
        i += size

        if itype == 1:  # Global
            if tag == 0x0:
                g["usage_page"] = value
            elif tag == 0x7:
                g["report_size"] = value
            elif tag == 0x8:
                g["report_id"] = value
            elif tag == 0x9:
                g["report_count"] = value
            elif tag == 0xA:
                stack.append(g.copy())
            elif tag == 0xB and stack:
                g = stack.pop()
        elif itype == 2:  # Local
            if tag == 0x0:
                local_usages.append((g["usage_page"], value))
            elif tag == 0x1:
                usage_min = value
            elif tag == 0x2:
                usage_max = value
        elif itype == 0:  # Main
            if tag == 0x9:  # Output
                bits = g["report_size"] * g["report_count"]
                payload = (bits + 7) // 8
                total = payload + (1 if g["report_id"] else 0)
                page = g["usage_page"]
                col_page, col_usage = collections[-1] if collections else (page, None)
                fallback = (page, col_usage if col_page == page else None)
                usages = local_usages or [fallback]
                seen = set()
                for page, usage in usages:
                    if (page, usage) in seen:
                        continue
                    seen.add((page, usage))
                    outputs.append(
                        OutputReport(
                            report_id=g["report_id"],
                            payload_bytes=payload,
                            total_bytes=total,
                            report_size=g["report_size"],
                            report_count=g["report_count"],
                            usage_page=page,
                            usage=usage,
                        )
                    )
            elif tag == 0xA:  # Collection
                if local_usages:
                    collections.append(local_usages[0])
                else:
                    collections.append((g["usage_page"], None))
            elif tag == 0xC:  # End Collection
                if collections:
                    collections.pop()
            local_usages = []
            usage_min = usage_max = None
    return outputs


def inspect_device(path: str) -> HidrawDevice:
    name, sys_vid, sys_pid = _sysfs_name(path)
    dev = HidrawDevice(path=path, vid=sys_vid, pid=sys_pid, name=name)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as exc:
        # Keep the sysfs identity so the caller can still say "found, but no
        # permission" instead of pretending the keyboard is absent.  The
        # kernel's report_descriptor attribute is usually world-readable even
        # when the /dev node is not, which lets us pick the vendor interface.
        dev.descriptor_error = str(exc)
        try:
            sysfs = (
                Path("/sys/class/hidraw") / Path(path).name / "device/report_descriptor"
            )
            dev.outputs = parse_report_descriptor(sysfs.read_bytes())
        except OSError:
            pass
        return dev
    try:
        bus, vid, pid = _read_info(fd)
        dev.bus = bus
        if vid:
            dev.vid, dev.pid = vid, pid
        try:
            dev.outputs = parse_report_descriptor(_read_descriptor(fd))
        except OSError as exc:
            dev.descriptor_error = str(exc)
        return dev
    finally:
        os.close(fd)


def list_devices() -> list[HidrawDevice]:
    devices = []
    for path in sorted(glob.glob("/dev/hidraw*")):
        try:
            devices.append(inspect_device(path))
        except OSError as exc:
            devices.append(
                HidrawDevice(path=path, vid=0, pid=0, descriptor_error=str(exc))
            )
    return devices


def score_device(dev: HidrawDevice) -> int:
    score = 0
    if dev.has_idff_output:
        score += 100
    if dev.has_17_byte_output:
        score += 60
    if any(r.usage_page in VENDOR_USAGE_PAGES for r in dev.outputs):
        score += 25
    lowered = dev.name.lower()
    if "vendor" in lowered or "rgb" in lowered:
        score += 10
    return score


def find_ak820(devices: list[HidrawDevice] | None = None) -> list[HidrawDevice]:
    devices = list_devices() if devices is None else devices
    candidates = [d for d in devices if d.matches_ak820]
    candidates.sort(key=lambda d: (-score_device(d), d.path))
    return candidates


def open_device(path: str) -> int:
    try:
        return os.open(path, os.O_RDWR)
    except PermissionError as exc:
        raise PermissionError(
            f"permission denied for {path}. Install linux/60-ak820.rules and reload udev, "
            "or run with sufficient permissions."
        ) from exc


def write_reports(fd: int, reports: list[bytes], delay: float = 0.0) -> int:
    """Write complete reports to a hidraw node.

    A hidraw write must contain the report ID when the descriptor uses numbered
    reports.  Our reports already start with 0xFF, so the 17 bytes are written
    verbatim on both numbered and unnumbered interfaces.
    """
    import time

    written = 0
    for report in reports:
        view = memoryview(report)
        while view:
            n = os.write(fd, view)
            if n <= 0:
                raise OSError("short write to hidraw")
            view = view[n:]
        written += len(report)
        if delay:
            time.sleep(delay)
    return written


def send_frame(leds, brightness: int = 255, path: str | None = None) -> int:
    """Convenience helper: build and send one full frame."""
    from .protocol import frame_reports

    if path is None:
        candidates = find_ak820()
        if not candidates:
            raise RuntimeError("AK820 not found (VID 0C45 / PID 1007)")
        path = candidates[0].path
    reports = frame_reports(leds, brightness=brightness)
    fd = open_device(path)
    try:
        return write_reports(fd, reports)
    finally:
        os.close(fd)


if __name__ == "__main__":
    for d in list_devices():
        print(d.summary())
