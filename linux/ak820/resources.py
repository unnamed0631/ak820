"""Resource paths that work both from the source tree and a PyInstaller bundle."""

from __future__ import annotations

import sys
from pathlib import Path


def resource_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[2]


def layout_path() -> Path:
    return resource_dir() / "data" / "layout.json"


def icon_path() -> Path:
    bundled = resource_dir() / "data" / "ak820.png"
    if bundled.exists():
        return bundled
    return Path(__file__).resolve().parent / "ak820.png"


def udev_rule_path() -> Path:
    bundled = resource_dir() / "data" / "60-ak820.rules"
    if bundled.exists():
        return bundled
    return Path(__file__).resolve().parents[1] / "60-ak820.rules"
