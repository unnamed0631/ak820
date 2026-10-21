"""Capture the desktop and turn it into per-key colours.

KDE Plasma exposes ``org.kde.KWin.ScreenShot2`` over D-Bus and returns raw
RGBA pixels in about 10 ms.  The GUI captures in a background sampler thread
at the selected interval and keeps only a 96x54 thumbnail for colour sampling,
so the Tk thread stays responsive.  The same API is available through
``gdbus`` when PyGObject is not bundled.  On other desktops we fall back to
the usual command-line screenshot tools.
"""

from __future__ import annotations

import colorsys
import contextlib
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Mapping, Sequence

from .protocol import BLACK, RGB

try:  # Pillow is an optional runtime dependency for the screen effect only.
    from PIL import Image
except (ImportError, OSError):  # pragma: no cover - Pillow may be absent
    Image = None  # type: ignore[assignment]

DEFAULT_MAX_AGE = 1.0
FAILURE_BACKOFF = 2.0

_lock = threading.Lock()
_last_frame = None
_last_thumb = None
_last_capture = 0.0
_last_attempt = 0.0
_last_error: str | None = None
_backend: str | None = None
_previous: list[RGB] | None = None
_target: list[RGB] | None = None
_target_at: float | None = None
_fade_from: list[RGB] | None = None

_sampler_lock = threading.Lock()
_sampler_thread: threading.Thread | None = None
_sampler_stop = threading.Event()
_sampler_enabled = threading.Event()
_sampler_interval = DEFAULT_MAX_AGE


class ScreenCaptureError(RuntimeError):
    pass


def available() -> bool:
    return Image is not None


def backend_name() -> str | None:
    return _backend


def last_error() -> str | None:
    return _last_error


def reset() -> None:
    global _last_frame, _last_thumb, _last_capture, _last_attempt
    global _previous, _target, _target_at, _fade_from, _last_error, _backend
    with _lock:
        _last_frame = None
        _last_thumb = None
        _last_capture = 0.0
        _last_attempt = 0.0
        _previous = None
        _target = None
        _target_at = None
        _fade_from = None
        _last_error = None
        _backend = None


def sampler_active() -> bool:
    return _sampler_enabled.is_set() and _sampler_thread is not None


def configure_sampler(enabled: bool, interval: float = DEFAULT_MAX_AGE) -> None:
    """Capture in a background thread while the screen effect is selected."""
    global _sampler_thread, _sampler_interval
    interval = max(0.1, min(10.0, float(interval)))
    with _sampler_lock:
        _sampler_interval = interval
        if enabled:
            _sampler_enabled.set()
            if _sampler_thread is None or not _sampler_thread.is_alive():
                _sampler_stop.clear()
                _sampler_thread = threading.Thread(
                    target=_sampler_loop,
                    args=(_sampler_stop, _sampler_enabled),
                    name="ak820-screen-sampler",
                    daemon=True,
                )
                _sampler_thread.start()
        else:
            _sampler_enabled.clear()


def stop_sampler() -> None:
    global _sampler_thread
    with _sampler_lock:
        _sampler_enabled.clear()
        _sampler_stop.set()
        _sampler_thread = None


def _sampler_loop(stop: threading.Event, enabled: threading.Event) -> None:
    while not stop.is_set():
        if not enabled.wait(0.2):
            continue
        with _sampler_lock:
            interval = _sampler_interval
        with contextlib.suppress(Exception):  # capture() records the error
            capture(max_age=interval)
        deadline = time.monotonic() + interval
        while not stop.is_set() and enabled.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            stop.wait(min(remaining, 0.2))


def capture(max_age: float = DEFAULT_MAX_AGE, force: bool = False):
    """Return a cached desktop screenshot as a Pillow image.

    ``max_age`` controls the screenshot refresh rate.  If every available
    backend fails, the last good frame is returned when one exists; otherwise
    :class:`ScreenCaptureError` is raised.
    """
    global _last_frame, _last_thumb, _last_capture, _last_attempt, _last_error
    global _backend
    if Image is None:
        raise ScreenCaptureError("Pillow is not installed")

    now = time.monotonic()
    with _lock:
        if (
            not force
            and _last_frame is not None
            and now - _last_capture < max_age
        ):
            return _last_frame
        if (
            not force
            and _last_error is not None
            and now - _last_attempt < FAILURE_BACKOFF
        ):
            if _last_frame is not None:
                return _last_frame
            raise ScreenCaptureError(_last_error)

    order = ["kwin", "gdbus", "spectacle", "grim", "import"]
    if _backend in order:
        order.remove(_backend)
        order.insert(0, _backend)

    errors = []
    for name in order:
        try:
            image = _CAPTURE[name]()
        except Exception as exc:  # noqa: BLE001 - try the next backend
            errors.append(f"{name}: {exc}")
            continue
        thumb = image.resize((96, 54), Image.Resampling.BOX)
        with _lock:
            _last_frame = image
            _last_thumb = thumb
            _last_capture = time.monotonic()
            _last_attempt = _last_capture
            _last_error = None
            _backend = name
        return image

    message = "; ".join(errors) if errors else "no screenshot backend available"
    with _lock:
        _last_attempt = now
        _last_error = message
        cached = _last_frame
    if cached is not None:
        return cached
    raise ScreenCaptureError(message)


def _capture_kwin():
    """Use KWin's ScreenShot2 D-Bus API (Plasma Wayland and X11)."""
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        raise ScreenCaptureError("no session bus")
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
    except Exception as exc:
        raise ScreenCaptureError(f"PyGObject unavailable: {exc}") from exc

    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    with tempfile.TemporaryFile() as fd:
        fd_list = Gio.UnixFDList.new()
        index = fd_list.append(fd.fileno())
        options = {
            "include-cursor": GLib.Variant("b", False),
            "native-resolution": GLib.Variant("b", True),
        }
        args = GLib.Variant("(a{sv}h)", (options, index))
        result, _ = bus.call_with_unix_fd_list_sync(
            "org.kde.KWin",
            "/org/kde/KWin/ScreenShot2",
            "org.kde.KWin.ScreenShot2",
            "CaptureWorkspace",
            args,
            GLib.VariantType("(a{sv})"),
            Gio.DBusCallFlags.NONE,
            3000,
            fd_list,
            None,
        )
        meta = result.unpack()[0]
        fd.seek(0)
        data = fd.read()

    return image_from_qimage(meta, data)


def _parse_kwin_metadata(text: str) -> dict:
    """Parse the text form printed by ``gdbus call``."""
    meta = {}
    for key, raw in re.findall(r"'([^']+)':\s*<([^<>]*)>", text):
        value = raw.strip()
        parts = value.split(None, 1)
        if len(parts) == 2 and parts[0].replace("_", "").isalnum():
            value = parts[1]
        value = value.strip("'")
        try:
            if key in {"width", "height", "stride", "format"}:
                meta[key] = int(value)
            elif key == "scale":
                meta[key] = float(value)
            elif key == "type":
                meta[key] = value
        except ValueError:
            continue
    return meta


def _capture_gdbus():
    """Use KWin's ScreenShot2 API through ``gdbus`` without PyGObject."""
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        raise ScreenCaptureError("no session bus")
    if not shutil.which("gdbus"):
        raise ScreenCaptureError("gdbus not found")
    path = _temp_name(".raw")
    try:
        args = [
            "gdbus",
            "call",
            "--session",
            "--dest",
            "org.kde.KWin",
            "--object-path",
            "/org/kde/KWin/ScreenShot2",
            "--method",
            "org.kde.KWin.ScreenShot2.CaptureWorkspace",
            "{'include-cursor': <false>, 'native-resolution': <true>}",
            "3",
        ]
        command = shlex.join(args) + " 3>" + shlex.quote(path)
        result = subprocess.run(
            command,
            shell=True,
            executable="/bin/sh",
            capture_output=True,
            timeout=5,
            check=False,
        )
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", "replace").strip()
            raise ScreenCaptureError(detail or "gdbus capture failed")
        meta = _parse_kwin_metadata(result.stdout.decode("utf-8", "replace"))
        if not meta:
            raise ScreenCaptureError("could not read KWin metadata")
        expected = int(meta.get("stride", 0)) * int(meta.get("height", 0))
        deadline = time.monotonic() + 0.5
        while expected and os.path.getsize(path) < expected:
            if time.monotonic() >= deadline:
                break
            time.sleep(0.002)
        with open(path, "rb") as handle:
            data = handle.read()
        return image_from_qimage(meta, data)
    finally:
        _unlink(path)


def image_from_qimage(meta: Mapping, data: bytes):
    """Decode the raw QImage payload returned by KWin ScreenShot2."""
    if Image is None:
        raise ScreenCaptureError("Pillow is not installed")
    stride = int(meta.get("stride") or 0)
    width = int(meta.get("width") or 0)
    height = int(meta.get("height") or 0)
    if stride <= 0 or not data:
        raise ScreenCaptureError("empty screenshot")
    if width <= 0:
        width = stride // 4
    if height <= 0:
        height = len(data) // stride
    if stride * height > len(data):
        raise ScreenCaptureError("truncated screenshot")

    fmt = int(meta.get("format", 16))
    raw_mode = {
        4: "BGRA",   # Format_RGB32 (little-endian memory order)
        5: "BGRA",   # Format_ARGB32
        6: "BGRA",   # Format_ARGB32_Premultiplied
        13: "RGB",   # Format_RGB888
        16: "RGBA",  # Format_RGBA8888
        17: "RGBA",  # Format_RGBA8888_Premultiplied
        18: "BGRA",  # Format_BGRX8888
        19: "BGRA",  # Format_BGRA8888
        20: "BGRA",  # Format_BGRA8888_Premultiplied
        21: "BGRA",  # Format_XRGB8888
    }.get(fmt)
    if raw_mode is None:
        raise ScreenCaptureError(f"unsupported QImage format {fmt}")

    if raw_mode == "RGB":
        return Image.frombytes("RGB", (width, height), data, "raw", "RGB", stride)
    return Image.frombytes(
        "RGBA", (width, height), data, "raw", raw_mode, stride
    ).convert("RGB")


def _capture_spectacle():
    if not shutil.which("spectacle"):
        raise ScreenCaptureError("spectacle not found")
    path = _temp_name(".png")
    try:
        result = subprocess.run(
            ["spectacle", "-b", "-n", "-f", "-o", path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=5,
            check=False,
        )
        if result.returncode != 0 or not os.path.getsize(path):
            detail = result.stderr.decode("utf-8", "replace").strip()
            raise ScreenCaptureError(detail or "spectacle failed")
        return Image.open(path).convert("RGB")
    finally:
        _unlink(path)


def _capture_grim():
    if not shutil.which("grim"):
        raise ScreenCaptureError("grim not found")
    path = _temp_name(".png")
    try:
        result = subprocess.run(
            ["grim", path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=5,
            check=False,
        )
        if result.returncode != 0 or not os.path.getsize(path):
            detail = result.stderr.decode("utf-8", "replace").strip()
            raise ScreenCaptureError(detail or "grim failed")
        return Image.open(path).convert("RGB")
    finally:
        _unlink(path)


def _capture_import():
    if not shutil.which("import"):
        raise ScreenCaptureError("ImageMagick import not found")
    if not os.environ.get("DISPLAY"):
        raise ScreenCaptureError("DISPLAY is not set")
    path = _temp_name(".png")
    try:
        result = subprocess.run(
            ["import", "-window", "root", path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=5,
            check=False,
        )
        if result.returncode != 0 or not os.path.getsize(path):
            detail = result.stderr.decode("utf-8", "replace").strip()
            raise ScreenCaptureError(detail or "import failed")
        return Image.open(path).convert("RGB")
    finally:
        _unlink(path)


_CAPTURE = {
    "kwin": _capture_kwin,
    "gdbus": _capture_gdbus,
    "spectacle": _capture_spectacle,
    "grim": _capture_grim,
    "import": _capture_import,
}


def _temp_name(suffix: str) -> str:
    fd, path = tempfile.mkstemp(prefix="ak820-screen-", suffix=suffix)
    os.close(fd)
    return path


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def _vivid(colour: tuple[int, int, int]) -> RGB:
    r, g, b = (c / 255.0 for c in colour)
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    s = min(1.0, s * 1.35)
    v = min(1.0, (v**0.85) * 1.15 + 0.03)
    r, g, b = colorsys.hsv_to_rgb(h, s, v)
    return RGB(round(r * 255), round(g * 255), round(b * 255))


def colors_from_image(
    image,
    keys: Sequence[dict],
    led_count: int,
    base: Mapping[int, RGB] | None = None,
) -> list[RGB]:
    """Sample the screen at each key's relative position.

    The image is box-filtered to a small grid first, so each LED represents a
    screen area rather than a single pixel.  Keys not present in ``keys`` keep
    their base colour.
    """
    if Image is None:
        raise ScreenCaptureError("Pillow is not installed")
    width, height = image.size
    if width <= 0 or height <= 0:
        raise ScreenCaptureError("empty screenshot")
    if image.size == (96, 54):
        grid = image.convert("RGB")
    else:
        grid = image.convert("RGB").resize((96, 54), Image.Resampling.BOX)
    pixels = grid.load()

    out = [base.get(i, BLACK) if base else BLACK for i in range(led_count)]
    max_x = max((k["x"] + k["w"] for k in keys), default=1) or 1
    max_y = max((k["y"] + k["h"] for k in keys), default=1) or 1
    for key in keys:
        x = min(95, max(0, int((key["x"] + key["w"] / 2) / max_x * 95)))
        y = min(53, max(0, int((key["y"] + key["h"] / 2) / max_y * 53)))
        out[key["led"]] = _vivid(pixels[x, y])
    return out


def _blend(old: RGB, new: RGB, alpha: float) -> RGB:
    return RGB(
        round(old.r + (new.r - old.r) * alpha),
        round(old.g + (new.g - old.g) * alpha),
        round(old.b + (new.b - old.b) * alpha),
    )


def screen_leds(
    t: float,
    base: Mapping[int, RGB] | Sequence[RGB],
    led_count: int,
    keys: Sequence[dict],
    speed: float = 1.0,
    max_age: float = DEFAULT_MAX_AGE,
) -> list[RGB]:
    """Capture, sample and fade each key toward the new screen colour.

    Capture happens at most once per ``max_age`` seconds.  Key colours are
    interpolated on every rendered frame over up to one second (or ``max_age``
    when shorter), so a slow capture still produces a smooth transition rather
    than a single visible jump.
    """
    global _previous, _target, _target_at, _fade_from
    del speed  # the screen effect is spatial, not speed-based
    if isinstance(base, Mapping):
        get = lambda i: base.get(i, BLACK)
    else:
        get = lambda i: base[i] if i < len(base) else BLACK
    fallback = [get(i) for i in range(led_count)]
    if Image is None:
        return fallback

    if sampler_active():
        with _lock:
            image = _last_thumb
        if image is None:
            return fallback
    else:
        try:
            image = capture(max_age=max_age)
        except Exception:  # noqa: BLE001 - keep the keyboard usable
            with _lock:
                previous = list(_previous) if _previous is not None else None
            if previous is not None and len(previous) == led_count:
                return previous
            return fallback
        with _lock:
            thumb = _last_thumb
        if thumb is not None:
            image = thumb

    base_map = (
        base
        if isinstance(base, Mapping)
        else {i: get(i) for i in range(led_count)}
    )
    target = colors_from_image(image, keys, led_count, base_map)

    with _lock:
        if (
            _previous is None
            or _target is None
            or len(_previous) != led_count
            or len(_target) != led_count
        ):
            _previous = list(target)
            _target = list(target)
            _fade_from = list(target)
            _target_at = t
            return list(target)

        if target != _target:
            _fade_from = list(_previous)
            _target = list(target)
            _target_at = t

        interval = max(0.1, min(1.0, max_age))
        started = _target_at if _target_at is not None else t
        alpha = max(0.0, min(1.0, (t - started) / interval))
        if alpha >= 1.0:
            _previous = list(_target)
        else:
            origin = _fade_from if _fade_from is not None else _previous
            _previous = [
                _blend(old, new, alpha) for old, new in zip(origin, _target)
            ]
        return list(_previous)
