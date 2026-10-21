#!/usr/bin/env python3
"""Extract the AK820 key/LED layout from the official app's DuiLib XML.

The official UI defines one <DeviceKeyButton> per logical key. Its
`userdata="light_N"` value is the LED index used by the RGB protocol, and
`pos`/`width`/`height` give the key's position in the layout artwork.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

DEFAULT_XML = Path("work/app/Skin/XML/DeviceXml/keyboarddevice.xml")
DEFAULT_OUT = Path("data/layout.json")

BTN_RE = re.compile(r"<DeviceKeyButton\b[^>]*>", re.DOTALL)
ATTR_RE = re.compile(r'([A-Za-z_][\w-]*)="([^"]*)"')


def parse_buttons(xml: str) -> list[dict]:
    keys = []
    for raw in BTN_RE.findall(xml):
        attrs = dict(ATTR_RE.findall(raw))
        if attrs.get("visible") != "true":
            continue
        userdata = attrs.get("userdata", "")
        m = re.fullmatch(r"light_(\d+)", userdata)
        if not m:
            continue
        try:
            x, y = (int(v) for v in attrs["pos"].split(",")[:2])
        except (KeyError, ValueError):
            continue
        keys.append(
            {
                "name": attrs.get("name", ""),
                "label": attrs.get("tooltip", ""),
                "led": int(m.group(1)),
                "x": x,
                "y": y,
                "w": int(attrs.get("width", 0)),
                "h": int(attrs.get("height", 0)),
                "visible": True,
            }
        )
    keys.sort(key=lambda k: (k["y"], k["x"], k["led"]))
    return keys


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--xml", type=Path, default=DEFAULT_XML)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    keys = parse_buttons(args.xml.read_text(encoding="utf-8"))
    if not keys:
        raise SystemExit(f"no visible DeviceKeyButton entries found in {args.xml}")

    min_x = min(k["x"] for k in keys)
    min_y = min(k["y"] for k in keys)
    max_x = max(k["x"] + k["w"] for k in keys)
    max_y = max(k["y"] + k["h"] for k in keys)

    led_indices = [k["led"] for k in keys]
    led_count = max(led_indices) + 1
    duplicates = sorted({i for i in led_indices if led_indices.count(i) > 1})
    unused = [i for i in range(led_count) if i not in set(led_indices)]

    # The official protocol writes 13 LEDs per group, in 12 reports. Keep the
    # group size and count in the layout so both frontends derive the same
    # frame length.
    group_size = 13
    groups = (led_count + group_size - 1) // group_size

    payload = {
        "model": "AJAZZ AK820 (wired RGB)",
        "source": "Skin/XML/DeviceXml/keyboarddevice.xml (official 2023 installer)",
        "vid": 0x0C45,
        "pid": 0x1007,
        "led_count": led_count,
        "group_size": group_size,
        "group_count": groups,
        "canvas": {
            "width": max_x - min_x,
            "height": max_y - min_y,
            "origin_x": min_x,
            "origin_y": min_y,
        },
        "keys": [
            {
                "name": k["name"],
                "label": k["label"],
                "led": k["led"],
                "x": k["x"] - min_x,
                "y": k["y"] - min_y,
                "w": k["w"],
                "h": k["h"],
            }
            for k in keys
        ],
        "unused_leds": unused,
        "duplicate_leds": duplicates,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"wrote {args.out}: {len(keys)} keys, {led_count} LEDs, {groups} groups")
    if duplicates:
        print(f"WARNING: duplicate LED indices: {duplicates}")


if __name__ == "__main__":
    main()
