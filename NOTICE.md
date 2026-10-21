# Third-party notices and provenance

This is an independent interoperability project. It is not affiliated with,
endorsed by, or supported by AJAZZ / 黑爵 or EVision.

## Protocol facts and key map

The EVision V2 protocol (USB `320F:505B`) and the hardware-verified key →
LED-slot mapping were cross-checked against:

- **evision-rgb** — https://github.com/HaritMT25/evision-rgb
  - MIT License, Copyright (c) 2026 Harit Tarwani.
  - Its protocol documentation and driver were verified on the same AJAZZ
    AK820 wired keyboard (firmware V0103).
  - The key-slot numbers embedded in `data/layout.json` are factual interface
    data (the keyboard's key map) taken from that project's generated layout.
    The Python/JavaScript implementations in this repository are independent
    and were validated against its packet builder.

The legacy 17-byte protocol was recovered by static analysis of the
user-supplied `AJAZZ AK820 Keyboard.exe` installer and documented in
`AK820_REVERSE_ENGINEERING.md`.

## Tooling

- **REA (Reverse Engineer Anything)** — https://github.com/morluto/rea,
  npm package `rea-agents`, used through its CLI and MCP stdio interface.
- **Ghidra 12.1.4** — National Security Agency, Apache License 2.0.
- **Eclipse Temurin JDK 21** — GPLv2 with Classpath Exception.
- **DuiLib** — the UI library used by the vendor application; see its own
  license in the extracted `DuiLib.dll` distribution.
- **7-Zip** — used to extract the NSIS installer.

## Vendor material

The original installer `AJAZZ AK820 Keyboard.exe` was supplied by the user.
It and the extracted application/assets remain the copyright of their
respective owners. They are kept only as analysis input and are not covered by
this project's MIT license. The keyboard icon in `linux/ak820/ak820.png` was
extracted from the installer for identification purposes; replace it if you
redistribute the app under a different branding.

AJAZZ, AK820 and EVision are trademarks of their respective owners.
