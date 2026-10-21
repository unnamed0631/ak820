"""Command line and GUI entry point for the AK820 Linux tool.

Supports both protocols found in this repository:

* EVision V2 (320F:505B) - the keyboard revision that is actually connected in
  most cases; per-key colours can be stored or streamed, and the firmware's
  built-in effects can be selected.
* Legacy 17-byte reports (0C45:1007) - the protocol recovered from the 2023
  Windows installer; per-key frames are streamed with software effects.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import backends, evision, hidraw, screen
from .effects import EFFECTS, effect_leds
from .protocol import BLACK, REPORT_LEN, RGB, frame_reports, group_reports, hexdump
from .resources import layout_path

VERSION = "0.1.1"


def load_layout() -> dict:
    return json.loads(layout_path().read_text(encoding="utf-8"))


def parse_fps(value: str) -> int:
    try:
        fps = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("FPS must be an integer 1..30") from exc
    if not 1 <= fps <= 30:
        raise argparse.ArgumentTypeError("FPS must be 1..30")
    return fps


def parse_screen_interval(value: str) -> float:
    try:
        interval = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "screen interval must be a number 0.1..10.0"
        ) from exc
    if not 0.1 <= interval <= 10.0:
        raise argparse.ArgumentTypeError(
            "screen interval must be 0.1..10.0 seconds"
        )
    return interval


def parse_hex(value: str) -> RGB:
    value = value.strip().lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    if len(value) != 6:
        raise argparse.ArgumentTypeError("expected a colour such as ff2d55")
    try:
        return RGB(*(int(value[i : i + 2], 16) for i in (0, 2, 4)))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def percent_to_alpha(percent: float) -> int:
    return max(0, min(255, round(percent * 255 / 100)))


def choose_device(path: str | None) -> hidraw.HidrawDevice:
    if path:
        dev = hidraw.inspect_device(path)
    else:
        devices = backends.candidates()
        if not devices:
            raise SystemExit(
                "No supported AK820 lighting interface found.\n"
                "Expected 320F:505B (EVision V2) or 0C45:1007 (17-byte protocol).\n"
                "Run `ak820 list`; if the keyboard is present but permission-denied, "
                "install linux/60-ak820.rules."
            )
        dev = devices[0]
    if not (
        dev.matches_evision_v2
        or (dev.matches_ak820 and dev.has_17_byte_output)
        or (
            (dev.vid, dev.pid) == (evision.VID, evision.PID)
            and dev.descriptor_error
            and not dev.outputs
        )
    ):
        raise SystemExit(
            f"{dev.path} ({dev.vid:04x}:{dev.pid:04x}) is not a supported lighting interface.\n"
            f"output reports: {[o.__dict__ for o in dev.outputs]}\n"
            f"note: {dev.descriptor_error or 'none'}"
        )
    return dev


def cmd_list() -> int:
    devices = hidraw.list_devices()
    if not devices:
        print("No /dev/hidraw* nodes found.")
        return 1
    for dev in devices:
        mark = ""
        if dev.matches_evision_v2 or (
            (dev.vid, dev.pid) == (evision.VID, evision.PID)
            and dev.descriptor_error
            and not dev.outputs
        ):
            mark = "  <-- AK820 EVision V2 (320F:505B)"
        elif dev.matches_ak820 and dev.has_17_byte_output:
            mark = "  <-- AK820 legacy 17-byte (0C45:1007)"
        elif dev.matches_ak820:
            mark = "  <-- AK820 (no usable lighting report found)"
        print(dev.summary() + mark)
        for out in dev.outputs:
            print(
                f"    output: report_id=0x{out.report_id:02x} "
                f"payload={out.payload_bytes}B total={out.total_bytes}B "
                f"usage=0x{out.usage_page:04x}/0x{out.usage:02x}"
                if out.usage is not None
                else f"    output: report_id=0x{out.report_id:02x} "
                f"payload={out.payload_bytes}B total={out.total_bytes}B "
                f"usage_page=0x{out.usage_page:04x}"
            )
        if dev.descriptor_error:
            print(f"    note: {dev.descriptor_error}")
    return 0


def cmd_doctor() -> int:
    devices = backends.candidates()
    rule = Path("/etc/udev/rules.d/60-ak820.rules")
    print(f"udev rule: {'installed' if rule.exists() else 'not installed'} ({rule})")
    if not devices:
        print("No supported AK820 lighting interface found.")
        print("Run `ak820 list` to show every hidraw node and its output reports.")
        return 1
    ok = True
    for dev in devices:
        access = os.access(dev.path, os.R_OK | os.W_OK)
        kind = "V2" if dev.matches_evision_v2 else "legacy"
        print(f"{dev.path}  {dev.vid:04x}:{dev.pid:04x}  {kind}  rw={'yes' if access else 'NO'}")
        if not access:
            ok = False
    if not ok:
        print("\nThe keyboard is present but this user cannot read/write the hidraw node.")
        print("Install the rule, reload udev, then unplug/replug the keyboard:")
        print("  sudo ./linux/install-udev.sh")
        print("  # or: sudo cp web/public/60-ak820.rules /etc/udev/rules.d/")
        print("  sudo udevadm control --reload-rules && sudo udevadm trigger")
        print("Then retry: ak820 doctor")
        return 1
    print("\nAccess looks OK. Try `ak820 info` (read-only).")
    return 0


def cmd_selftest() -> int:
    layout = load_layout()
    keys = layout["keys"]
    leds = layout["led_count"]
    groups = layout["group_count"]
    reports = frame_reports([RGB(255, 255, 255)] * leds, brightness=255)
    print(f"model          : {layout['model']}")
    print(f"legacy VID:PID : {layout['vid']:04x}:{layout['pid']:04x}")
    print(f"v2 VID:PID     : {layout['v2']['vid']:04x}:{layout['v2']['pid']:04x}")
    print(
        f"keys / LEDs    : {len(keys)} / {leds} (legacy), {len(keys)} / {layout['v2']['map_size']} slots (v2)"
    )
    print(f"groups         : {groups} x {layout['group_size']} LEDs")
    print(f"legacy reports : {len(reports)} x {REPORT_LEN} bytes")
    sample = evision.build(evision.CMD_READ_CAPS, 0x22)
    print(f"v2 sample      : {sample[:12].hex(' ')} … ({len(sample)} bytes)")
    assert evision.checksum(sample) == int.from_bytes(sample[1:3], "little")
    assert evision.build(evision.CMD_READ_CAPS, 0x22) == bytes.fromhex(
        "0425000322000000000000000000000000000000000000000000000000000000"
        "0000000000000000000000000000000000000000000000000000000000000000"
    )
    print("first legacy group:")
    print(hexdump(group_reports([RGB(255, 0, 0)] * 13, brightness=255)[:4]))
    print("selftest OK")
    return 0


def cmd_image_selftest() -> int:
    if not screen.available():
        print("Pillow is not available", file=sys.stderr)
        return 1
    from io import BytesIO

    from PIL import Image

    source = Image.new("RGB", (8, 6), (12, 34, 56))
    for fmt in ("PNG", "JPEG"):
        buffer = BytesIO()
        source.save(buffer, format=fmt)
        buffer.seek(0)
        with Image.open(buffer) as decoded:
            decoded.load()
            if decoded.size != source.size:
                raise RuntimeError(f"{fmt} size mismatch: {decoded.size}")
            pixel = decoded.convert("RGB").getpixel((0, 0))
            if fmt == "PNG" and pixel != (12, 34, 56):
                raise RuntimeError("PNG pixel mismatch")
        print(f"{fmt}: OK")
    return 0


def cmd_info(args) -> int:
    dev = choose_device(args.device)
    print(f"device: {dev.summary()}")
    if dev.matches_evision_v2:
        with evision.V2Device(dev.path) as v2:
            info = v2.info()
            print(f"caps: {v2.capabilities().hex(' ')}")
            print(
                f"mode={info.mode} ({info.mode_id}) brightness={info.brightness} "
                f"speed={info.speed} direction={info.direction} random={info.random} "
                f"color={info.color} colorset={info.colorset}"
            )
    else:
        print("legacy 17-byte protocol; no readable configuration block")
    return 0


def cmd_send(args) -> int:
    layout = load_layout()
    dev = choose_device(args.device)
    backend = backends.open_backend(dev)
    colour = args.color
    leds = [colour] * layout["led_count"]
    alpha = percent_to_alpha(args.brightness)
    try:
        if backend.kind == "v2":
            if args.live:
                backend.send_frame(leds, alpha, layout["keys"])
                backend.end_stream()
                print(f"sent one live frame to {dev.path}")
            else:
                backend.send_persistent(leds, layout["keys"])
                print(f"stored per-key colours on {dev.path} (mode=custom)")
        else:
            backend.send_frame(leds, alpha)
            print(f"sent {len(frame_reports(leds))} reports to {dev.path}")
    finally:
        backend.close()
    return 0


def cmd_stream(args) -> int:
    layout = load_layout()
    dev = choose_device(args.device)
    backend = backends.open_backend(dev)
    keys = layout["keys"]
    base = {k["led"]: args.color for k in keys}
    alpha = percent_to_alpha(args.brightness)
    print(f"streaming {args.effect} to {dev.path} at {args.fps} fps; Ctrl+C to stop")
    screen.configure_sampler(
        args.effect == "screen", args.screen_interval
    )
    start = time.monotonic()
    frames = 0
    last = start
    try:
        while args.duration <= 0 or time.monotonic() - start < args.duration:
            frame_start = time.monotonic()
            leds = effect_leds(
                args.effect,
                frame_start,
                base,
                layout["led_count"],
                keys,
                speed=args.speed,
                screen_interval=args.screen_interval,
            )
            if backend.kind == "v2":
                backend.send_frame(leds, alpha, keys)
            else:
                backend.send_frame(leds, alpha)
            frames += 1
            now = time.monotonic()
            if now - last >= 2.0:
                print(f"  {frames / (now - last):.1f} fps")
                frames = 0
                last = now
            elapsed = time.monotonic() - frame_start
            time.sleep(max(0.0, 1.0 / args.fps - elapsed))
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        screen.stop_sampler()
        if backend.kind == "v2":
            try:
                backend.end_stream()
            except (OSError, evision.ProtocolError) as exc:
                print(f"warning: could not stop stream: {exc}", file=sys.stderr)
        backend.close()
    return 0


def cmd_effect(args) -> int:
    dev = choose_device(args.device)
    if not dev.matches_evision_v2:
        raise SystemExit(
            "Hardware effects are only available on the EVision V2 (320F:505B) revision.\n"
            "Use `ak820 stream --effect rainbow` for the legacy 17-byte protocol."
        )
    with evision.V2Device(dev.path) as v2:
        info = v2.set_effect(
            mode=args.mode,
            brightness=args.hw_brightness,
            speed=args.hw_speed,
            direction=args.direction,
            random=args.random,
            color=args.color,
            variant=args.variant,
        )
        print(
            f"applied: mode={info.mode} brightness={info.brightness} "
            f"speed={info.speed} direction={info.direction} color={info.color}"
        )
    return 0


def cmd_off(args) -> int:
    layout = load_layout()
    dev = choose_device(args.device)
    backend = backends.open_backend(dev)
    try:
        if backend.kind == "v2":
            backend.send_persistent([BLACK] * layout["led_count"], layout["keys"])
        else:
            backend.send_frame([BLACK] * layout["led_count"], 255)
        print("LEDs set to black")
    finally:
        backend.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ak820",
        description="AJAZZ AK820 (wired RGB) controller and protocol reference implementation.",
    )
    p.add_argument("--version", action="version", version=f"ak820 {VERSION}")
    p.add_argument("--selftest", action="store_true", help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="command")

    sub.add_parser("gui", help="open the Tk desktop UI (default)")
    sub.add_parser("list", help="list hidraw devices and their output reports")
    sub.add_parser(
        "selftest", help="validate layout and both report builders without hardware"
    )
    sub.add_parser("image-selftest", help=argparse.SUPPRESS)
    sub.add_parser("doctor", help="check hidraw permissions and the udev rule")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--device", help="explicit /dev/hidrawN path")
    common.add_argument(
        "--brightness", type=float, default=60.0, help="0..100 (default 60)"
    )

    info = sub.add_parser("info", parents=[common], help="read the V2 config block")
    info.set_defaults(func=cmd_info)

    send = sub.add_parser("send", parents=[common], help="send one colour to all keys")
    send.add_argument(
        "--color", type=parse_hex, default=RGB(255, 255, 255), help="RRGGBB"
    )
    send.add_argument(
        "--live", action="store_true", help="V2: one direct frame instead of storing"
    )
    send.set_defaults(func=cmd_send)

    stream = sub.add_parser("stream", parents=[common], help="stream a software effect")
    stream.add_argument(
        "--color",
        type=parse_hex,
        default=RGB(255, 255, 255),
        help="base colour (RRGGBB)",
    )
    stream.add_argument("--effect", choices=EFFECTS, default="rainbow")
    stream.add_argument(
        "--fps", type=parse_fps, default=15, help="1..30 (default 15)"
    )
    stream.add_argument(
        "--screen-interval",
        type=parse_screen_interval,
        default=1.0,
        help=(
            "background capture interval in seconds, 0.1..10.0 "
            "(default 1.0)"
        ),
    )
    stream.add_argument("--speed", type=float, default=1.0)
    stream.add_argument(
        "--duration", type=float, default=0, help="seconds; 0 = until Ctrl+C"
    )
    stream.set_defaults(func=cmd_stream)

    effect = sub.add_parser(
        "effect", parents=[common], help="set a firmware effect (V2 only)"
    )
    effect.add_argument("--mode", choices=evision.MODES, default="normal")
    effect.add_argument("--hw-brightness", type=int, choices=range(5), default=3)
    effect.add_argument("--hw-speed", type=int, choices=range(5), default=2)
    effect.add_argument("--direction", type=int, choices=(0, 1), default=0)
    effect.add_argument("--random", action="store_true")
    effect.add_argument("--variant", type=int, choices=(0, 1, 2, 3), default=None)
    effect.add_argument("--color", type=parse_hex, default=None)
    effect.set_defaults(func=cmd_effect)

    off = sub.add_parser("off", parents=[common], help="black out the keyboard")
    off.set_defaults(func=cmd_off)
    return p


def main(argv: list[str] | None = None) -> int:
    p = build_parser()
    args = p.parse_args(argv)
    if args.selftest:
        return cmd_selftest()
    command = args.command or "gui"
    if command == "list":
        return cmd_list()
    if command == "selftest":
        return cmd_selftest()
    if command == "image-selftest":
        return cmd_image_selftest()
    if command == "doctor":
        return cmd_doctor()
    if hasattr(args, "func"):
        try:
            return args.func(args)
        except (PermissionError, OSError, RuntimeError, evision.ProtocolError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    try:
        from .gui import run
    except ImportError as exc:
        print(f"Tk GUI unavailable: {exc}", file=sys.stderr)
        return 1
    run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
