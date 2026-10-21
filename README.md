# AJAZZ AK820 Linux Software

Reverse-engineered software for AJAZZ AK820 keyboard.
Made with REA.

- **Linux app** (`linux/`) — Tk GUI, CLI and an AppImage.
- **Browser app** (`web/`) — no installation required, Chromium only.

## Releases

Download the prebuilt Linux AppImage from the
[releases page](https://github.com/PlexTDM/ak820/releases).

| Release                                                    | Asset                             |
| ---------------------------------------------------------- | --------------------------------- |
| [v1](https://github.com/PlexTDM/ak820/releases/tag/v1)     | `AJAZZ-AK820-x86_64.AppImage`     |

## Linux app

Requires Python 3.10+ with Tk and Pillow for the screen effect.

### Build and run

```bash
./linux/build-appimage.sh
chmod +x dist/AJAZZ-AK820-x86_64.AppImage
./dist/AJAZZ-AK820-x86_64.AppImage
```

The build creates `work/venv-app`, runs PyInstaller and downloads
`appimagetool` on first use. If FUSE is unavailable, add
`--appimage-extract-and-run` to the command.

Install the hidraw permission rule once:

```bash
sudo ./linux/install-udev.sh
# unplug/replug the keyboard
```

![Browser UI](docs/browser.png)

## Browser app

Requires Chrome, Edge or another Chromium browser. WebHID needs a secure
context: `http://localhost` or HTTPS. It does not work on `file://` and is not
available in Firefox or Safari.

```bash
cd web
bun i
bun run dev
# http://localhost:8080
```

On Linux, Chrome needs read/write access to `/dev/hidraw*`. Install the udev
rule once, then replug the keyboard

```bash
sudo cp web/public/60-ak820.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger
```

Close the AJAZZ app, OpenRGB and SignalRGB first. In the device picker, choose
the entry whose collection is Vendor `0xFF1C` / Usage `0x92`.

### CLI

The AppImage opens the GUI when run without arguments. Commands are also
available through `--appimage-extract-and-run`:

```bash
APP="./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run"

$APP list
$APP doctor
$APP selftest
$APP info
$APP effect --mode breath --hw-brightness 3 --color 00a0ff
$APP stream --effect rainbow --fps 15
$APP stream --effect screen --fps 15 --screen-interval 1.0
$APP send --color ff0000
$APP off
```

From the source tree, use `PYTHONPATH=linux python3 -m ak820 <command>`.

| Command    | Purpose                                              |
| ---------- | ---------------------------------------------------- |
| `list`     | List hidraw devices and output reports               |
| `doctor`   | Check permissions and the udev rule                  |
| `selftest` | Validate layout and packet builders without hardware |
| `info`     | Read the V2 configuration block                      |
| `effect`   | Set a firmware effect (V2 only)                      |
| `stream`   | Stream a software effect                             |
| `send`     | Send one colour, or store it persistently on V2      |
| `off`      | Black out the keyboard                               |

`stream` accepts `--effect`, `--fps` (1–30), `--speed`, `--duration` and
`--screen-interval` (screen effect only, 0.1–10 seconds). Use `--device
/dev/hidrawN` to select a specific interface.

### Screen effect and theme

The **Screen** effect captures the desktop in a background thread and fades each
key to the new sampled colour. On KDE Plasma it uses KWin's `ScreenShot2` D-Bus
API (PyGObject when available, otherwise `gdbus`), falling back to `spectacle`,
`grim` or ImageMagick `import`.

Override theme detection with `AK820_THEME`:

```bash
AK820_THEME=dark  ./dist/AJAZZ-AK820-x86_64.AppImage
AK820_THEME=light ./dist/AJAZZ-AK820-x86_64.AppImage
AK820_THEME="$HOME/.local/share/color-schemes/MyScheme.colors" \
  ./dist/AJAZZ-AK820-x86_64.AppImage
```

Without KDE configuration, the app uses a built-in dark palette.

## Development

```bash
# Python tests (no keyboard or KDE session required)
PYTHONPATH=linux python3 -m unittest discover -s tests -v

# Web checks
cd web
bun install
bun run typecheck
bun test
bun run build
```

`vp check` formats, lints and type-checks the web app. The Tk live-theme test is
skipped automatically when no display is available.

### Project layout

```text
linux/ak820/                 Tk GUI, CLI, hidraw, protocols, theme, screen capture
linux/build-appimage.sh      PyInstaller + AppImage build
web/                         TypeScript WebHID app (Tailwind CSS + SCSS)
web/app.ts                   browser UI
web/protocol.ts              protocol builders and software effects
web/layout.json              key/LED/slot map used by the browser
data/layout.json             shared source layout
tools/                       layout extraction and V2 slot annotation
tests/                       Python tests
web/tests/                   browser protocol tests
AK820_REVERSE_ENGINEERING.md full protocol and reverse-engineering notes
```

## License

MIT — see [LICENSE](LICENSE). Third-party attributions, vendor material and
trademarks are listed in [NOTICE.md](NOTICE.md).
