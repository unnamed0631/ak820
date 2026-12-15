# AJAZZ AK820

Linux control software for the wired AJAZZ AK820 RGB keyboard — a native GPUI
desktop app, a WebHID browser app, and a Python CLI. Supports the EVision V2
revision (`320F:505B`) and the legacy 17-byte revision (`0C45:1007`).

[Download the latest release](https://github.com/unnamed0631/ak820/releases/latest)

## Screenshots

![GPUI desktop app](docs/desktop.png)

![WebHID browser app](docs/web.png)

## Features

- **Per-key painting** on the 75% AK820 layout with palettes, hex colours,
  brightness, selection and drag painting.
- **Software effects**: static, rainbow, wave, breathe, scan, average screen
  colour, off.
- **Firmware effects** for EVision V2: all 19 modes with live preview,
  brightness, speed, direction, variants and random colour. Apply writes the
  effect to the keyboard.
- **Direct hardware control** over hidraw (desktop/CLI) or WebHID (browser):
  send one frame, store persistent per-key colours on V2, live streaming,
  blackout, profile save/load.
- **Fast screen effect** on KDE: averages the desktop using KWin's
  `ScreenShot2` D-Bus API without launching Spectacle; fallback to `grim` or
  ImageMagick `import`. Smooth cross-fades respect the capture interval.

## Desktop app (GPUI)

### Download

Grab `ak820-desktop-x86_64-linux` from the
[latest release](https://github.com/unnamed0631/ak820/releases/latest):

```bash
chmod +x ak820-desktop-x86_64-linux
./ak820-desktop-x86_64-linux
```

Needs a Linux Wayland or X11 session with a Vulkan/OpenGL driver. Install the
hidraw permission rule once, then replug the keyboard:

```bash
sudo cp linux/60-ak820.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger
```

Close other RGB tools (AJAZZ, OpenRGB, SignalRGB) before connecting.

### Build from source

The repo pins nightly Rust (`rust-toolchain.toml`) and uses parallel rustc
frontend (`-Z threads=8`, `.cargo/config.toml`) plus fast profiles (`-O2`,
no LTO, stripped release; no debuginfo in dev).

```bash
# Arch dependencies
sudo pacman -S --needed base-devel pkgconf fontconfig wayland libxkbcommon \
  libxcb libxkbcommon-x11 vulkan-icd-loader

cargo build --release --manifest-path desktop/Cargo.toml
./desktop/target/release/ak820-desktop
```

The desktop app detects the first supported AK820 interface automatically.
Profiles are stored at `~/.config/ak820/profile.json`.

## Web app

Requires Chromium (Chrome, Edge, Opera) with WebHID over `http://localhost` or
HTTPS. Install the udev rule above if needed.

```bash
cd web
bun install
bun run dev
```

Build static files with `bun run build` (output in `web/dist/`). The web app
mirrors the desktop feature set: painting, software effects including average
screen colour (browser screen-share permission required), firmware-effect
preview simulation, V2 firmware writes, profiles and live streaming.

## CLI

The Python CLI talks directly to `/dev/hidraw*` and has no GUI dependencies:

```bash
PYTHONPATH=linux python3 -m ak820 list
PYTHONPATH=linux python3 -m ak820 doctor
PYTHONPATH=linux python3 -m ak820 selftest
PYTHONPATH=linux python3 -m ak820 info
PYTHONPATH=linux python3 -m ak820 effect --mode breath --hw-brightness 3 --color 00a0ff
PYTHONPATH=linux python3 -m ak820 stream --effect rainbow --fps 15
PYTHONPATH=linux python3 -m ak820 stream --effect screen --fps 15
PYTHONPATH=linux python3 -m ak820 send --color ff0000
PYTHONPATH=linux python3 -m ak820 off
```

## Development

```bash
# Python CLI/protocol tests (no keyboard required)
PYTHONPATH=linux python3 -m unittest discover -s tests -v

# GPUI desktop
cargo test --release --manifest-path desktop/Cargo.toml

# Web
cd web
bun run typecheck
bun test
bun run build
```

## Project layout

```text
desktop/                 Rust + GPUI desktop app
linux/ak820/             Python CLI, hidraw/protocol drivers, screen capture
web/                     TypeScript WebHID app (Vite+ / Tailwind + SCSS)
data/layout.json         Canonical 82-key layout, LED and V2 slot map
tests/                   Python tests
tools/                   Layout extraction helpers
docs/                    App screenshots
```

## Notes

- Protocol details and reverse-engineering notes live in local `AGENT.md`
  (intentionally untracked).
- Both protocols are implemented: EVision V2 (`320F:505B`) is hardware-tested;
  the legacy `0C45:1007` path is from static analysis of the 2023 installer.
- This is an independent interoperability project, not affiliated with AJAZZ
  or EVision. See [NOTICE.md](NOTICE.md) and [LICENSE](LICENSE).
