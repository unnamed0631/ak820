#!/usr/bin/env python3
"""Add EVision V2 LED slots to the shared layout.

The 320F:505B (wired AK820) firmware addresses LEDs as
``slot = column * 8 + row`` in a 16x8 matrix.  The key -> slot mapping below is
the hardware-verified mapping published by the MIT-licensed
https://github.com/HaritMT25/evision-rgb project (originating from the
official app's key map, command 0x07).  It is factual interface data; see
AK820_REVERSE_ENGINEERING.md for attribution and the verification method.
"""

from __future__ import annotations

import json
from pathlib import Path

SLOTS = {
    "Esc": 0,
    "F1": 8,
    "F2": 16,
    "F3": 24,
    "F4": 32,
    "F5": 40,
    "F6": 48,
    "F7": 56,
    "F8": 64,
    "F9": 72,
    "F10": 80,
    "F11": 88,
    "F12": 96,
    "Delete": 114,
    "Grave": 1,
    "1": 9,
    "2": 17,
    "3": 25,
    "4": 33,
    "5": 41,
    "6": 49,
    "7": 57,
    "8": 65,
    "9": 73,
    "0": 81,
    "Minus": 89,
    "Equal": 97,
    "Backspace": 105,
    "Home": 121,
    "Tab": 2,
    "Q": 10,
    "W": 18,
    "E": 26,
    "R": 34,
    "T": 42,
    "Y": 50,
    "U": 58,
    "I": 66,
    "O": 74,
    "P": 82,
    "LBracket": 90,
    "RBracket": 98,
    "Backslash": 106,
    "PageUp": 122,
    "CapsLock": 3,
    "A": 11,
    "S": 19,
    "D": 27,
    "F": 35,
    "G": 43,
    "H": 51,
    "J": 59,
    "K": 67,
    "L": 75,
    "Semicolon": 83,
    "Quote": 91,
    "Enter": 107,
    "PageDown": 115,
    "LShift": 4,
    "Z": 20,
    "X": 28,
    "C": 36,
    "V": 44,
    "B": 52,
    "N": 60,
    "M": 68,
    "Comma": 76,
    "Period": 84,
    "Slash": 92,
    "RShift": 108,
    "Up": 116,
    "End": 123,
    "LCtrl": 5,
    "LWin": 13,
    "LAlt": 21,
    "Space": 45,
    "RAlt": 77,
    "Fn": 85,
    "RCtrl": 93,
    "Left": 109,
    "Down": 117,
    "Right": 125,
}

LABEL_TO_NAME = {
    "Esc": "Esc",
    "Delete": "Delete",
    "`": "Grave",
    "-": "Minus",
    "+": "Equal",
    "BackSpace": "Backspace",
    "Home": "Home",
    "Tab": "Tab",
    "[": "LBracket",
    "]": "RBracket",
    "\\\\": "Backslash",
    "Rightshift": "RShift",
    "Right Alt": "RAlt",
    "Right Ctrl": "RCtrl",
    "PageUp": "PageUp",
    "CapsLock": "CapsLock",
    ";": "Semicolon",
    "'": "Quote",
    "Enter": "Enter",
    "PageDown": "PageDown",
    ",": "Comma",
    ".": "Period",
    "/": "Slash",
    "End": "End",
    "Up": "Up",
    "Ctrl": "LCtrl",
    "Win": "LWin",
    "Alt": "LAlt",
    "Space": "Space",
    "Fn": "Fn",
    "Left": "Left",
    "Down": "Down",
}
for i in range(1, 13):
    LABEL_TO_NAME[f"F{i}"] = f"F{i}"
for ch in "1234567890":
    LABEL_TO_NAME[ch] = ch
for ch in "QWERTYUIOPASDFGHJKLZXCVBNM":
    LABEL_TO_NAME[ch] = ch


def reference_name(key: dict) -> str:
    label = key["label"]
    if label == "Shift":
        return "LShift"
    if label == "Right":
        # Bottom row: Right Alt (x~289), Right Ctrl (x~347), Right arrow (x~441).
        if key["x"] < 300:
            return "RAlt"
        if key["x"] < 400:
            return "RCtrl"
        return "Right"
    return LABEL_TO_NAME[label]


def main() -> None:
    path = Path("data/layout.json")
    layout = json.loads(path.read_text(encoding="utf-8"))
    missing = []
    used = {}
    for key in layout["keys"]:
        name = reference_name(key)
        slot = SLOTS.get(name)
        if slot is None:
            missing.append((key["name"], key["label"], name))
            continue
        key["slot"] = slot
        used.setdefault(slot, []).append(key["label"])
    if missing:
        raise SystemExit(f"unmapped keys: {missing}")
    duplicates = {s: v for s, v in used.items() if len(v) > 1}
    if duplicates:
        raise SystemExit(f"duplicate slots: {duplicates}")
    layout["v2"] = {
        "vid": 0x320F,
        "pid": 0x505B,
        "usage_page": 0xFF1C,
        "usage": 0x92,
        "report_id": 4,
        "packet_size": 64,
        "map_size": 128,
        "note": "slot = column * 8 + row; verified mapping from the official key map (cmd 0x07)",
    }
    path.write_text(
        json.dumps(layout, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"added slots to {len(layout['keys'])} keys; {len(used)} unique slots")


if __name__ == "__main__":
    main()
