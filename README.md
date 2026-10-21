# AJAZZ AK820 Linux / WebHID control

An independent, documented replacement for the Windows-only
`AJAZZ AK820 Keyboard.exe`, with two frontends:

- **Browser app** (`web/`) — WebHID, no installation, Chrome/Edge.
- **Linux AppImage** (`dist/AJAZZ-AK820-x86_64.AppImage`) — Tk + hidraw,
  self-contained, plus an `ak820` CLI.

It supports both lighting protocols found while reverse engineering:

| Device                                                    | Protocol                           | Status                                                                                          |
| --------------------------------------------------------- | ---------------------------------- | ----------------------------------------------------------------------------------------------- |
| `320F:505B` “Evision AK820” (wired, firmware V0103)       | EVision V2, 64-byte vendor reports | verified on hardware: config read, firmware effects, live streaming, persistent per-key colours |
| `0C45:1007` (the revision targeted by the 2023 installer) | 17-byte output reports             | recovered by static analysis; no device available to test                                       |

Read the full write-up: **[AK820_REVERSE_ENGINEERING.md](AK820_REVERSE_ENGINEERING.md)**.

![Browser UI](docs/browser.png)

## Quick start

### Browser

```bash
cd web
python3 -m http.server 8080
# open http://localhost:8080 in Chrome or Edge
```

Click **Connect keyboard**, pick the AK820, and paint keys. The page
auto-detects V2 vs legacy. WebHID does not work on `file://` and is not
available in Firefox/Safari.

### AppImage

```bash
chmod +x dist/AJAZZ-AK820-x86_64.AppImage
./dist/AJAZZ-AK820-x86_64.AppImage
```

For non-root access to `/dev/hidraw*`, install the udev rule once:

```bash
sudo ./linux/install-udev.sh
# unplug/replug the keyboard
```

CLI:

```bash
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run list
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run doctor
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run selftest
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run info
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run effect --mode breath --hw-brightness 3 --color 00a0ff
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run stream --effect rainbow --fps 15
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run send --color ff0000
```

From the source tree, use `python3 linux/ak820_main.py <command>` instead.

## Build

```bash
./linux/build-appimage.sh
# -> dist/AJAZZ-AK820-x86_64.AppImage
```

The build uses PyInstaller in `work/venv-app` and downloads `appimagetool`
on first use.

## Safety

Only documented lighting commands are implemented. The tools never write
keymaps, macros, capabilities or firmware. Persistent per-key colours use the
same 384-byte custom-colour area as the official app and are read back for
verification. Use at your own risk; see the legal and safety notes in the
full document.
