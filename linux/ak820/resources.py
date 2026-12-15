"""Repository resource paths for the Python CLI."""

from __future__ import annotations

from pathlib import Path


def layout_path() -> Path:
    return Path(__file__).resolve().parents[2] / "data" / "layout.json"
