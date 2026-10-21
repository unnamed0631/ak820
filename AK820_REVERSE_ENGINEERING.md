# AJAZZ AK820 (wired RGB) — reverse engineering & Linux / WebHID control

**Status:** the application was extracted, statically analysed with REA + Ghidra, and
reimplemented as a browser app and a self-contained AppImage. The connected
keyboard revision (`320F:505B`) uses a _different_ protocol than the 2023
installer (`0C45:1007`); both are implemented. The `320F:505B` path was
validated on hardware: config read, firmware-effect write/readback, live
streaming, one-shot direct frames and persistent per-key custom colours all
succeeded. The browser WebHID frontend was also confirmed working after the
udev rule was installed. See [Validation](#12-validation).

---

## 0. TL;DR

| Artifact                           | What it is                                         |
| ---------------------------------- | -------------------------------------------------- |
| `AJAZZ AK820 Keyboard.exe`         | Original 2023 NSIS installer (44,508,432 bytes)    |
| `work/extracted/app.7z`            | 42.6 MB payload embedded in the installer          |
| `work/app/`                        | Extracted DuiLib/MFC application (1,490 files)     |
| `web/`                             | Browser app using WebHID (supports both protocols) |
| `dist/AJAZZ-AK820-x86_64.AppImage` | Tk + hidraw desktop app and CLI                    |
| `linux/ak820/`                     | Python protocol/backend/UI source                  |
| `data/layout.json`                 | 82 keys, legacy LED indices and V2 slots           |
| `tools/`                           | Layout extraction and V2 slot annotation scripts   |

**Connected device in this machine:** `320F:505B` “Evision AK820” (two HID
interfaces). The 2023 installer's configuration targets `0C45:1007`; its only
HID output path is a 17-byte `HidD_SetOutputReport` call. The connected board
exposes a 64-byte vendor report (report ID `4`, usage page `0xFF1C`, usage
`0x92`) and uses the EVision V2 protocol. The toolchain therefore supports both
and auto-selects the EVision V2 protocol when the vendor collection is present.

---

## 1. Safety, legality and scope

- This is an **interoperability** project for hardware the user owns. It is not
  affiliated with AJAZZ / 黑爵 or EVision.
- The tools **only** send documented lighting commands:
  - legacy: the 17-byte colour reports reproduced from the vendor app;
  - V2: begin/end, read/write config, read/write custom colours, direct frame,
    direct end. Keymap, macro, capability and firmware writes are **not**
    implemented.
- Persistent per-key colours write the same 384-byte custom-colour area the
  official app writes, and are read back for verification.
- Do not run two RGB programs at once. They share the V2 vendor collection; the
  keyboard echoes every packet to every open handle.
- The vendor installer, extracted assets and icon remain the copyright of their
  owners. The original `.exe` is kept only as analysis input. Our source is MIT
  licensed; see `LICENSE` and `NOTICE.md`.

---

## 2. Target identification

```text
File:        AJAZZ AK820 Keyboard.exe
Size:        44,508,432 bytes
SHA-256:     ab398b4abf7e231c3cf4bdd055d0f876d01d4c8045b7bc00e1ab4cca4b97e548
Type:        PE32 executable (GUI), Intel i386, 6 sections, NSIS installer
NSIS:        2.46.5-Unicode
Company:     深圳市黑爵同创电子科技有限公司
Product:     AK820 有线RGB Keyboard
Version:     1.0.0.0
```

The PE has a small ~29 KB stub and a 44 MB overlay. `7z` identifies the overlay
as an NSIS archive (`NSIS-Park-3 Unicode`, deflate). It is not a self-extracting
7-Zip or Inno Setup archive.

The extracted application (`app.7z` → `work/app`) is:

```text
File:        AJAZZ AK820 有线RGB Keyboard.exe
Size:        3,678,792 bytes
SHA-256:     93316d45e62776bf1099c8c57ecb326fd8eadbde4fefa9a13ad491fc203e3b5b
PE:          x86, image base 0x400000
Sections:    .text 0x237c57, .rdata 0x8a608, .data 0x8000,
             .gfids 0x19fe8, .giats 0x10, .tls 9, .rsrc 0x6e890, .reloc 0x2b4e8
Imports:     HID.DLL, SETUPAPI.DLL, DuiLib.dll, HookDLL.dll, MFC (static),
             WINHTTP, WINMM, gdiplus, ole32, shell32, …
PDB path:    \Output\NeoUsb.pdb
```

The installer also contains `DuiLib.dll` (1.5 MB), `HookDLL.dll` (45 KB),
`AudioRecord.exe`, a `Skin/` tree, `DefaultData/*.json`, fonts and
`SDK/{x86,x64}/vista/osConfLib.dll` (audio/DirectShow helper, not the HID
protocol).

---

## 3. Extracting the installer

```bash
mkdir -p work/extracted
7z x -o work/extracted "AJAZZ AK820 Keyboard.exe"

mkdir -p work/app
7z x -o work/app work/extracted/app.7z
```

`7z` reported 10 files in the NSIS archive and 1,490 files / 72,346,181 bytes in
`app.7z`. The main parts:

```text
app/
  AJAZZ AK820 有线RGB Keyboard.exe   (main DuiLib app)
  DuiLib.dll
  HookDLL.dll
  AudioRecord.exe
  DefaultData/
    Keyboard.json        key assignments, VID/PID, light settings
    default_light.json   effect names and values
    color_option_info.config
  Skin/
    XML/DeviceXml/keyboarddevice.xml   the on-screen keyboard (82 visible keys)
    Kb/, light/, keyset/, …
  SDK/…/osConfLib.dll
```

The `Keyboard.json` config for this model:

```json
{
  "DevciesChipmodel": "VS11K34A",
  "DeviceNUMInfo": "eevision_A_kb_001_20180108_ak60",
  "DeviceName": "keyboard",
  "DeviceType": "keyboard",
  "PID": 4103,
  "VID": 3141
}
```

`3141 = 0x0C45`, `4103 = 0x1007`. That is the **legacy** revision targeted by
this installer. The connected board is `320F:505B` (EVision V2); see §7.

---

## 4. Setting up REA

[REA](https://github.com/morluto/rea) (“Reverse Engineer Anything”) is an
MCP/CLI toolkit that drives local analysis engines. It was installed locally so
nothing was written to global npm locations:

```bash
# REA 6.7.0, local to the project
npm install --prefix work/tools rea-agents@latest
work/tools/node_modules/.bin/rea --version
```

Native analysis needs a provider. Ghidra 12.1.4 was installed with Temurin
JDK 21:

```bash
# Downloaded into work/toolchain/
#   jdk-21.0.12.1+1/
#   ghidra_12.1.4_PUBLIC/

export JAVA_HOME="$PWD/work/toolchain/jdk-21.0.12.1+1"
export GHIDRA_INSTALL_DIR="$PWD/work/toolchain/ghidra_12.1.4_PUBLIC"
export PATH="$JAVA_HOME/bin:$PATH"
export GHIDRA_HEADLESS_MAXMEM=2G

work/tools/node_modules/.bin/rea doctor
```

`rea doctor` reported the Ghidra provider healthy (`ghidra`, `ghidra-platform`,
`ghidra-architecture`, `ghidra-installation` all OK). Two environment issues
were resolved:

1. **Ghidra rejects non-ASCII filenames.** The extracted executable name
   contains `有线RGB`, so it was copied to an ASCII path:
   ```bash
   cp "work/app/AJAZZ AK820 有线RGB Keyboard.exe" work/target/ak820-app.exe
   ```
   The SHA-256 is preserved (`93316d…`).
2. **The REA Ghidra bridge uses a Unix-domain socket.** The agent sandbox blocks
   `socket(AF_UNIX)`, so analysis commands were run with the sandbox lifted for
   that process. Ghidra's user settings directory was created explicitly at
   `~/.config/ghidra`.

Initial analysis:

```bash
work/tools/node_modules/.bin/rea analyze work/target/ak820-app.exe \
  --provider ghidra --format md
```

It produced Evidence `ev_b23efd0a49297727be1d66e106c8341524c70ee7101385073640c422f3f471ae`
and a binary overview: 17,528 procedures, 6,857 strings, image base `0x400000`.

For multi-query work, a small MCP stdio client (`work/rea_client.py`) kept one
Ghidra session open and called `open_binary`, `search_procedures`,
`procedure_pseudo_code`, `procedure_callers`, `procedure_callees`, `xrefs`,
`address_name` and `resolve_containing_procedure`. The raw replies are saved
under `work/rea-results/`. Important: REA's `list_names` exceeded the MCP
transport budget; use the CLI/JSON output if you need the complete symbol
table.

The exact REA setup is reproducible from `work/rea_client.py` and the commands
above. It is not required to run the finished tools.

---

## 5. What the official app is

The app is a native Win32 **DuiLib** application with statically linked MFC
(Visual Studio 2015 runtime, `/guard:cf`). There is no Electron, Qt or .NET
payload. The `Qt` strings found by a naive `strings | grep` are substrings of
MFC/DuiLib symbols, not the Qt framework.

```mermaid
flowchart LR
  A[NSIS installer<br/>2.46.5 Unicode] --> B[app.7z<br/>42.6 MB]
  B --> C[DuiLib/MFC app<br/>3.6 MB PE32]
  C --> D[Skin XML + JSON<br/>layouts, effects, assignments]
  C --> E[HID.DLL + SETUPAPI.DLL]
  E --> F[Keyboard HID interfaces]
  C --> G[HookDLL.dll<br/>keyboard hook]
  C --> H[AudioRecord.exe<br/>audio-light input]
```

Useful recovered class names (MSVC RTTI / MFC):

- `CEevisionUSBDevice` — vtable `0x695548`, constructor `0x4b1fc0`.
- `CEevisionKeyboardDevice` — vtable `0x694ae4`, constructor `0x48e690`;
  `0x48e9a0` returns the literal `L"EevisionKeyboardDevice"`.
- `CEevisionHS6533Device`, `CEevisionMouseDevice`,
  `CEevisionMousePadDevice`.
- `CDeviceKeyButtonUI` — constructor `0x433860`; explains the `+0xc78`
  colour/intensity fields used by the UI.
- `CKeyboardProfiledata`, `CLightControlUI`, `CDeviceProfileUI`.

### 5.1 HID enumeration and open

`FUN_004b5ac0` enumerates HID interfaces:

```c
HidD_GetHidGuid(&guid);
DeviceInfoSet = SetupDiGetClassDevsW(&guid, NULL, NULL, 0x12);
SetupDiEnumDeviceInterfaces(...);
SetupDiGetDeviceInterfaceDetailW(...);
```

`FUN_004b5cc0` opens the preparsed data and queries attributes/caps:

```c
HidD_GetPreparsedData(handle, &preparsed);
HidD_GetAttributes(handle, &attrs);
HidP_GetCaps(preparsed, &caps);
HidP_GetSpecificButtonCaps(...);
HidP_GetSpecificValueCaps(...);
```

It also extracts `&mi_` and `&col` from the interface path (the `vid_…&pid_…`
format strings are in the DuiLib string table at `0x6931d6`).

The embedded HID helper (path at `+0x20`, handle at `+0x1c`) opens with
`CreateFileW` (`FUN_004b6730`) and reads overlapped input reports
(`FUN_004b6880`). In the keyboard object the helper is embedded at about
`+0x898`, which puts the handle at `+0x8b4` — the value passed to
`HidD_SetOutputReport` by the lighting routine. This offset is an inference
from the field layout, not a recovered class declaration.

### 5.2 The lighting send routine

All twelve `HidD_SetOutputReport` calls in the executable are in
`FUN_00486f50` (RVA `0x486f50`, 1,947 bytes). There is no `HidD_SetFeature`,
`DeviceIoControl` or `WriteFile` HID path. The routine:

1. Checks `this+0x1898` (connected flag);
2. iterates a vector at `this+0x17b0`, using the length at `this+0x17d4`;
3. reads each `CDeviceKeyButtonUI`'s R/G/B and intensity (`+0`, `+1`, `+2`,
   `+3`);
4. scales each channel as `min(0xF7, (channel * intensity) >> 8)`;
5. fills R[0..15], G[0..15], B[0..15] stack arrays;
6. sends the twelve 17-byte reports listed below through
   `HidD_SetOutputReport(*(HANDLE *)(this + 0x8b4), buf, 0x11)`.

The exact calls (Intel syntax from the binary):

```asm
004871ab  mov BYTE PTR [ebp-0x10],0xff      ; report byte 0
004871c8  mov BYTE PTR [ebp-0x10+1],0x22    ; bank
004871d9  mov BYTE PTR [ebp-0x10+2],0xaa    ; command
...
00487216  mov ecx,DWORD PTR [eax+0x8b4]     ; HID handle
0048721d  call DWORD PTR ds:0x639940        ; HidD_SetOutputReport
```

The function's only data/code reference is the function-pointer table at
`0x694a00`. That table has **no code xref** in the image (it is probably a
member-object vtable produced by the skin/UI factory), so the caller that
drives the per-group loop could not be resolved statically. This is recorded as
an unknown in §6.4; the report sequence itself is fully recovered.

---

## 6. Legacy 17-byte protocol (`0C45:1007`)

### 6.1 Report format

`HidD_SetOutputReport` is called with **17 bytes**:

| Offset | Value            | Meaning                                             |
| -----: | ---------------- | --------------------------------------------------- |
|      0 | `0xFF`           | report ID (or first data byte; see §6.4)            |
|      1 | `0x22` or `0x44` | bank / driver select                                |
|      2 | `0xAA`–`0xAF`    | colour page / register                              |
|      3 | `0x00`           | padding                                             |
|   4–10 | 7 bytes          | colour component data                               |
|  11–16 | `0x00`           | padding (the vendor app leaves these uninitialised) |

The vendor app never writes bytes 11–16; our implementation sends zeros.

### 6.2 The twelve reports per group

For a group of up to 13 LEDs, the routine sends, in this exact order:

|   # |   Bank | Command | Data     |
| --: | -----: | ------: | -------- |
|   1 | `0x22` |  `0xAA` | R[0..6]  |
|   2 | `0x22` |  `0xAD` | R[7..12] |
|   3 | `0x44` |  `0xAA` | R[0..6]  |
|   4 | `0x44` |  `0xAD` | R[7..12] |
|   5 | `0x22` |  `0xAB` | G[0..6]  |
|   6 | `0x22` |  `0xAE` | G[7..12] |
|   7 | `0x44` |  `0xAB` | G[0..6]  |
|   8 | `0x44` |  `0xAE` | G[7..12] |
|   9 | `0x22` |  `0xAC` | B[0..6]  |
|  10 | `0x22` |  `0xAF` | B[7..12] |
|  11 | `0x44` |  `0xAC` | B[0..6]  |
|  12 | `0x44` |  `0xAF` | B[7..12] |

The 7+6 split is why the report carries only 13 LEDs. The two banks receive the
same 13 colours. Two hardware interpretations fit the code equally well:

- two LED-driver banks / halves that mirror the data, or
- double buffering where both pages are written with the same frame.

The reimplementation reproduces the sequence exactly; it does not guess which
interpretation is correct. If you have the `0C45:1007` hardware, this is the
first thing to probe.

### 6.3 Scaling and layout

Each channel is `min(0xF7, (component * intensity) >> 8)`. The vendor UI stores
an intensity byte per key (`Alpha` values 0 or 254 in `Keyboard.json`). The
maximum usable value is therefore **247**, not 255.

The skin XML defines 126 `DeviceKeyButton` elements, of which **82 are visible**
(the AK820's 75% layout). Each visible button has `userdata="light_N"`; the
suffix is the LED index used by the protocol:

- 82 keys, LED indices 0–115, 34 unused slots.
- 9 groups of 13 LEDs (last group has 12), 108 reports per full frame.
- Examples: Esc `light_0`, F1 `light_1`, Delete `light_56`, Space `light_108`,
  Right arrow `light_115`.

The full map is generated by `tools/extract_layout.py` into
`data/layout.json`.

### 6.4 Open questions / limitations

1. **Report ID vs data byte.** Windows' `HidD_SetOutputReport` includes the
   report ID in the buffer. `0xFF` is consistent with a report ID, but the
   value is unusual. The browser app auto-detects whether the collection exposes
   a `reportId=0xFF` report with a 16-byte payload, else uses `reportId=0` with
   17 bytes. On hidraw, writing the full 17 bytes is correct in either case.
2. **Group advance.** The routine handles one 13-LED group. The caller that
   moves to the next group was not resolved (the function-pointer table at
   `0x694a00` has no code reference). Our implementation sends groups in
   ascending LED order and assumes the firmware advances its write pointer.
3. **Banks `0x22`/`0x44`.** See §6.2.
4. **Trailing bytes.** The vendor app leaves bytes 11–16 uninitialised; we send
   zeros.
5. **Hardware test.** No `0C45:1007` device was available. The 17-byte
   implementation is static-analysis-only.

### 6.5 Example report

A white group at full brightness (247 after clamping):

```text
ff 22 aa 00 f7 f7 f7 f7 f7 f7 f7 00 00 00 00 00 00
ff 22 ad 00 f7 f7 f7 f7 f7 f7 00 00 00 00 00 00 00
ff 44 aa 00 f7 f7 f7 f7 f7 f7 f7 00 00 00 00 00 00
ff 44 ad 00 f7 f7 f7 f7 f7 f7 00 00 00 00 00 00 00
…
```

`linux/ak820/protocol.py` prints this with `python3 linux/ak820/protocol.py`.

---

## 7. EVision V2 protocol (`320F:505B`) — the connected board

### 7.1 Discovery

The machine has an “Evision AK820” with two HID interfaces:

```text
320f:505b  Evision AK820
  MI_00  input0: keyboard + 1-byte LED output + 64-byte feature report
  MI_01  input1: keyboard report ID 1, consumer ID 3,
                  vendor ID 4 (usage page 0xFF1C, usage 0x92),
                  output 63 bytes, input 63 bytes (64 with the report ID)
```

The vendor interface is the second one. Its report descriptor (sysfs
`report_descriptor`) contains:

```text
06 1C FF        Usage Page (Vendor 0xFF1C)
09 92           Usage 0x92
A1 01           Collection (Application)
85 04           Report ID 4
19 00 2A FF 00  Usage Minimum 0, Maximum 255
15 00 26 FF 00  Logical Minimum 0, Maximum 255
75 08 95 3F     Report Size 8, Report Count 63
91 00           Output (Data, Array, Absolute)
19 00 29 FF     …
81 00           Input (Data, Array, Absolute)
C0
```

So the transport is **report ID 4, 64 bytes total**, with a 63-byte payload.
The keyboard **echoes every packet** on the input report; every open program
sees the echo.

### 7.2 Why the 2023 installer does not drive it

- The installer's model config is `0C45:1007`; the connected board is
  `320F:505B`.
- The executable's string tables contain no `320F`/`505B` identifiers.
- Its only HID output path is the 17-byte `HidD_SetOutputReport` routine
  (§6). It imports no `HidD_SetFeature`, and never calls `WriteFile` on a HID
  handle.
- The connected vendor interface has no 17-byte output report; its only output
  is report ID 4 with 63 data bytes.

Conclusion: the installer targets a different hardware revision. The EVision
V2 protocol below is required for the connected board; it was cross-checked
against the MIT-licensed [evision-rgb](https://github.com/HaritMT25/evision-rgb)
project, which verified it on the same keyboard (firmware V0103).

### 7.3 Packet

```text
offset  0     1..2          3     4         5..6           7        8..63
        0x04  checksum LE   cmd   length    offset LE      status   data (≤ 0x38)
checksum = (sum of bytes 3..63) & 0xFFFF
status   = 0 in a good reply; 0xFF = unsupported command
```

Every command is a request/echo transaction. Wait for the echo before sending
the next packet. Echo latency is a few milliseconds; firing without waiting
loses data.

### 7.4 Commands used

|    Cmd | Meaning                                                  | Direction                    |
| -----: | -------------------------------------------------------- | ---------------------------- |
| `0x01` | begin configuration                                      | write                        |
| `0x02` | end configuration (applies config/custom, leaves direct) | write                        |
| `0x03` | read capabilities                                        | read                         |
| `0x05` | read config                                              | read                         |
| `0x06` | write config                                             | write                        |
| `0x07` | read key map                                             | read (not used by the tools) |
| `0x0A` | read custom colours                                      | read                         |
| `0x0B` | write custom colours                                     | write                        |
| `0x12` | direct frame (live, not stored)                          | write                        |
| `0x13` | end direct mode                                          | write                        |
| `0x1B` | read LED table                                           | read (not used)              |

The tools deliberately exclude capability/keymap/macro writes (`0x04`,
`0x08`, `0x09`, `0x15`, `0x17`, `0x1C`, `0xAA`) and firmware-update paths.

### 7.5 Config block (profile 0, 0x1D bytes)

```text
[0]  profile          [1]  mode             [2]  brightness 0..4
[3]  speed 0..4       [4]  direction 0/1     [5]  random colour
[6..8] R,G,B          [18] variant 0..3 (Surmount) / colorset
```

The tool reads the block, modifies only the requested fields, writes it back in
one begin/end transaction, and verifies the readback.

### 7.6 Firmware effects

|   Id | Name            |   Id | Name     |   Id | Name             |
| ---: | --------------- | ---: | -------- | ---: | ---------------- |
| `01` | Corrugated      | `08` | Ripples  | `0F` | Rain             |
| `02` | Cloud           | `09` | Traverse | `10` | Scan             |
| `03` | Serpentine      | `0A` | Stars    | `11` | Surmount         |
| `04` | Spectrum        | `0B` | Flowers  | `12` | Speed            |
| `05` | Breath          | `0C` | Roll     | `14` | Custom (per-key) |
| `06` | Normal / static | `0D` | Wave     |      |                  |
| `07` | Reaction        | `0E` | Cartoon  |      |                  |

The official app does not expose direction and variant for every mode. Its
`FUN_00415010` handler maps the visible controls as follows:

| Field     | Modes                                              | Values                                                       |
| --------- | -------------------------------------------------- | ------------------------------------------------------------ |
| direction | Serpentine (`03`), Roll (`0C`), Speed (`12`)        | `0` = Clockwise / Down to up / Outside in; `1` = opposite   |
| variant   | Surmount (`11`)                                    | `0..3`                                                       |
| colorset  | Custom (`14`)                                      | colour area, stored in the same byte as variant              |

All other modes must omit these fields. Sending `variant` to a non-Surmount
mode overwrites the custom colour-area byte; the desktop app therefore hides
the controls and only adds the fields that the selected mode supports.

### 7.7 LED indices

`slot = column * 8 + row` in a 16×8 matrix (128 slots). The AK820 populates 82.
Examples:

| Key  | Slot | Key   | Slot | Key    | Slot |
| ---- | ---: | ----- | ---: | ------ | ---: |
| Esc  |    0 | F1    |    8 | Q      |   10 |
| A    |   11 | Space |   45 | Delete |  114 |
| Home |  121 | Left  |  109 | Right  |  125 |

The mapping in `data/layout.json` was cross-checked against the
hardware-verified key map from evision-rgb; all 82 slots are unique.

### 7.8 Sequences

**Firmware effect (stored):**

```text
read config 0x05 (0x1D)
modify fields
0x01 begin
0x06 write config (0x1D bytes at 0)
0x02 end
read config 0x05 and compare
```

**Per-key colours (stored):**

```text
read config, set mode = 0x14, colorset = 0
0x01 begin
0x06 write config
0x0B write 384 bytes (7 × 56-byte chunks at 0)
0x02 end
read config + read custom (0x0A) and compare
```

**Live animation:**

```text
0x12 × 7 chunks per frame (384 bytes, 56 bytes each)
keep-alive at least every ~150 ms
0x13 to leave direct mode
```

### 7.9 Firmware quirks

1. **Brightness 5 turns the LEDs off.** Valid range is 0..4.
2. Custom mode always displays **area 0**; the colorset byte is ignored.
3. Config and colours apply on **END (`0x02`)**. Writing mode=custom and the
   area-0 colours in one transaction avoids a flash of the previous frame.
4. Direct mode times out back to the stored effect after the last frame.
5. END also leaves direct mode.

### 7.10 Packet parity check

The Python and JavaScript builders produce the same bytes as evision-rgb's
builder for the tested commands:

```text
0x03 read caps : 04 25 00 03 22 00 00 00 …
0x06 write cfg : 04 b9 01 06 1d 00 00 00 …
0x12 direct    : 04 86 06 12 38 38 00 00 …
0x0B custom    : 04 47 06 0b 38 00 00 00 …
```

`linux/ak820/__main__.py selftest` also asserts the known `0x03` packet.

---

## 8. Implementations

```mermaid
flowchart TB
  L[data/layout.json<br/>82 keys · legacy LED · V2 slot]
  P[shared protocol logic]
  L --> P
  P --> W[web/<br/>WebHID TS]
  P --> A[linux/ak820<br/>Python + hidraw]
  A --> C[CLI: list/info/send/effect/stream/off]
  A --> G[Tk GUI]
  G --> I[AppImage]
```

### 8.1 Shared layout

`data/layout.json` is generated from the official skin XML and annotated with
V2 slots:

```bash
python3 tools/extract_layout.py   # XML -> 82 keys, light_N indices
python3 tools/add_v2_slots.py     # add column*8+row slots
```

Each key has: `name`, `label`, `led` (legacy), `slot` (V2), `x`, `y`, `w`,
`h`. `canvas` holds the artwork dimensions.

### 8.2 Browser (WebHID)

Files: `web/index.html`, `web/styles/main.scss`, `web/app.ts`, `web/protocol.ts`,
`web/types.ts`, `web/layout.json`, `web/package.json`, `web/vite.config.ts`,
`web/tailwind.config.cjs`, `web/postcss.config.cjs`, `web/public/60-ak820.rules`.

![Browser UI](docs/browser.png)

```bash
cd web
bun install
bun run dev          # http://localhost:8080 in Chrome/Edge
bun run build        # static bundle in web/dist/
```

Features:

- auto-detects V2 (`320F:505B`) vs legacy (`0C45:1007`);
- click/drag painting, right-click erase, palette and hex input;
- brightness, speed, FPS;
- software effects: static, rainbow, wave, breathe, scan, off;
- **V2 firmware effects** (stored on the keyboard);
- **V2 per-key persistent colours** (with readback verification);
- **V2 live streaming** via `0x12` and `0x13`;
- legacy live streaming via the 108 reports/frame;
- profile save/load (JSON);
- device/collection/report inspector and log.

WebHID requires a secure context; `http://localhost` qualifies, `file://` does
not. Firefox and Safari do not implement WebHID. The 0xFF/0x00 report-ID mode
for legacy is auto-detected; the app falls back to report ID 0 if `0xFF` fails.

### 8.3 AppImage + CLI

Files: `linux/ak820/{protocol,evision,hidraw,backends,effects,screen,theme,gui,__main__}.py`,
`linux/ak820_main.py`, `linux/ak820.desktop`, `linux/60-ak820.rules`,
`linux/build-appimage.sh`.

```bash
./dist/AJAZZ-AK820-x86_64.AppImage
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run list
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run doctor
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run selftest
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run info
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run effect \
  --mode breath --hw-brightness 3 --hw-speed 2 --color 00a0ff
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run stream \
  --effect rainbow --fps 15 --duration 10
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run stream \
  --effect screen --fps 15 --screen-interval 1.0 --duration 10
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run send --color ff0000
./dist/AJAZZ-AK820-x86_64.AppImage --appimage-extract-and-run off
```

From the source tree, replace the AppImage prefix with
`python3 linux/ak820_main.py`.

The GUI has a scrollable sidebar, a live canvas preview, per-key painting,
software effects, firmware effects, persistent custom colours, live streaming,
profiles and a log. It reads the active KDE Plasma colour scheme and fonts at
startup and re-applies them when the system theme changes; `AK820_THEME` can
force `dark`, `light`, `kde` or a specific `.colors` file.

The desktop app also:

- scans hidraw devices every two seconds and shows only a no-device screen when
  none is present;
- accepts live FPS `1..30` (the keyboard's maximum);
- provides a **Screen** software effect that mirrors the desktop, using KWin
  `ScreenShot2` over D-Bus (via PyGObject or `gdbus`) when available and
  `spectacle` / `grim` / ImageMagick `import` otherwise; a background sampler
  captures every 0.1–10 s (default 1 s) and each key fades to the new sampled
  colour between captures;
- shows the firmware direction selector only for Serpentine, Roll and Speed,
  and the variant selector only for Surmount (section 7.6).

**Permissions.** `/dev/hidraw*` is usually root-only. Install the bundled rule:

```bash
sudo ./linux/install-udev.sh
# unplug/replug the keyboard
```

The rule uses `TAG+="uaccess"`, so the logged-in desktop user gets access
without running the app as root. The rule covers both `320F:505B` and
`0C45:1007`.

**Build.** `./linux/build-appimage.sh` creates a venv, runs PyInstaller
(onedir), assembles an AppDir and calls `appimagetool` (downloaded on first
run). The output is about 46 MB. The AppImage has no FUSE requirement when run
with `--appimage-extract-and-run`.

### 8.4 Protocol modules

- `linux/ak820/protocol.py` — legacy 17-byte builder + scaling + hexdump.
- `linux/ak820/evision.py` — EVision V2 transport, allow-list, config/custom
  writes, direct streaming.
- `linux/ak820/backends.py` — selects legacy vs V2 and maps 116 legacy LED
  colours to 128 V2 slots.
- `web/protocol.ts` — TypeScript mirror of both builders and the effects.

`linux/ak820/__main__.py selftest` and `web/protocol.ts` are kept in sync; the
known V2 `read caps` packet is asserted in both.

---

## 9. How the pieces fit

```mermaid
sequenceDiagram
  participant App as Browser/Tk
  participant OS as Linux hidraw / WebHID
  participant KB as AK820 (V2)
  App->>OS: write 04 cmd len off data
  OS->>KB: SET_REPORT (report ID 4)
  KB-->>OS: input report (echo)
  OS-->>App: inputreport / read()
  App->>App: match checksum+cmd+offset
  Note over App,KB: next chunk only after echo
```

```mermaid
flowchart LR
  S[Static colour / effect] --> B[build 384-byte slot frame]
  B --> V{V2 or legacy?}
  V -->|V2| D[0x12 × 7 chunks]
  V -->|legacy| R[108 × 17-byte reports]
  D --> K[Keyboard]
  R --> K
```

---

## 10. Validation performed

| Check                      | Result                                                                                        |
| -------------------------- | --------------------------------------------------------------------------------------------- |
| Installer extraction       | 10 NSIS files; 1,490 app files; hashes above                                                  |
| REA doctor                 | Ghidra 12.1.4 provider healthy                                                                |
| Ghidra analysis            | 17,528 procedures, 6,857 strings; send routine + HID layer recovered                          |
| Legacy packet builder      | 12 reports/group, 108/frame, lengths 17                                                       |
| V2 packet builder          | byte-identical to evision-rgb for caps/config/direct/custom samples                           |
| V2 transport/state machine | simulated echo device: info, set_effect, set_custom + readback, 7 direct chunks, direct end   |
| Layout extraction          | 82 visible keys, 116 legacy LEDs, 82 unique V2 slots                                          |
| Browser smoke test         | headless Chromium: 82 keys rendered, 82 distinct rainbow colours, no console errors           |
| AppImage                   | built (46 MB), `selftest` passes, screen stream verified via `gdbus`                           |
| Tk GUI                     | launches without exceptions (6 s smoke run)                                                   |
| Desktop no-device state    | controls hidden; auto-refresh switches back when a device is found                            |
| Desktop Screen effect      | KWin `ScreenShot2` via PyGObject/`gdbus`, background sampler, fading transitions verified     |
| Firmware capability UI     | direction only for Serpentine/Roll/Speed; variant only for Surmount                           |
| Hardware, 320F:505B        | `info` read; `effect` write + readback; `stream`; `send --live`; `send` persistent + readback |
| Browser WebHID             | user-confirmed working after installing the udev rule                                         |
| Legacy hardware            | not present                                                                                   |

The browser smoke test was run with Playwright headless Chromium against
`python3 -m http.server` (82 keys, 82 distinct rainbow colours, no console
errors). WebHID itself was then confirmed in a real Chromium session by the
user. The V2 state machine was additionally exercised against a socket-pair
simulator (`work/test_v2_sim.py`) that echoes packets exactly like the
keyboard, and the final build was exercised on the physical keyboard.

To reproduce the hardware checks after installing the udev rule:

```bash
python3 linux/ak820_main.py doctor    # checks the udev rule and rw access
python3 linux/ak820_main.py list      # expect 320f:505b, report_id 4/63B
python3 linux/ak820_main.py info      # reads config, no writes
python3 linux/ak820_main.py send --color ff0000 --live
python3 linux/ak820_main.py effect --mode breath --hw-brightness 3
python3 linux/ak820_main.py stream --effect rainbow --fps 10 --duration 10
python3 linux/ak820_main.py stream --effect screen --fps 15 --duration 10
```

If anything goes wrong, `off` blacks the LEDs and unplugging the keyboard
restores its stored effect.

### 10.1 hidraw / WebHID gotchas fixed in 0.1.1

Three details caused the first hardware run to fail even though the protocol
was correct:

1. `struct hidraw_devinfo` is **8 bytes** (`u32 bustype; s16 vendor; s16
product`), not 12. Parsing it as three `u32` reads vendor+product as one
   dword and produces a bogus VID such as `505b320f:0000`. Use `<IHH`.
2. `HIDIOCGRDESC` rejects `desc.size = 4096` on this kernel. Query
   `HIDIOCGRDESCSIZE` first and pass the exact descriptor size. The sysfs
   `report_descriptor` file is a reliable fallback.
3. WebHID's `requestDevice` must filter by `usagePage: 0xFF1C, usage: 0x92`
   for the V2 board. A bare VID/PID filter also matches the boot-keyboard
   interface, which Chrome refuses to open with “Failed to open the device.”

Run `ak820 doctor` after installing the udev rule; it reports the exact node,
protocol, and read/write state.

---

## 11. Troubleshooting

| Symptom                                 | Check                                                                                                                                                                        |
| --------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `permission denied for /dev/hidrawN`    | run `ak820 doctor`; install `linux/60-ak820.rules`, reload udev, replug                                                                                                      |
| `No supported AK820 lighting interface` | `python3 linux/ak820_main.py list`; look for `320f:505b` usage `0xff1c/0x92` report `0x04`, or `0c45:1007` report `0xFF` 16B                                                 |
| `list` shows `505b320f:0000`            | fixed in 0.1.1 (hidraw_devinfo parsing); use the rebuilt source/AppImage                                                                                                     |
| Two `320f:505b` nodes                   | the vendor interface is the one with `id=0x04 63B up=0xff1c/0x92`; the keyboard interface has 1-byte LED outputs                                                             |
| V2 `no reply to cmd …`                  | close other RGB apps (they share the echo channel); check permissions; the tool retries twice                                                                                |
| V2 `device status 0xff`                 | unsupported command; the tools do not send these                                                                                                                             |
| Browser says WebHID unavailable         | use Chrome/Edge over `http://localhost`, not `file://`                                                                                                                       |
| Browser `Failed to open the device`     | install the udev rule and replug; pick the Vendor `0xFF1C`/`0x92` entry (or use “Show all HID interfaces”); close other RGB apps; Flatpak/Snap Chrome may need device access |
| Legacy painting does nothing            | the device may use report ID 0 rather than 0xFF; the browser falls back after an error, and hidraw writes the full 17 bytes                                                  |
| Brightness looks wrong on V2            | firmware brightness is 0..4; 5 = off. Live direct frames are scaled in software                                                                                              |
| Custom colours do not stick             | V2 custom mode displays area 0 only; use “Store per-key” and verify the readback                                                                                             |
| AppImage won't start                    | run with `--appimage-extract-and-run` if FUSE is unavailable                                                                                                                 |

---

## 12. File inventory

```text
AJAZZ AK820 Keyboard.exe              original installer (analysis input)
AK820_REVERSE_ENGINEERING.md           this document
README.md                              quick start
LICENSE                                MIT (our source)
NOTICE.md                              attribution / third-party notices
data/layout.json                       82 keys, LED + V2 slot map
tools/extract_layout.py                XML -> layout
tools/add_v2_slots.py                  V2 slot annotation
web/index.html, styles/main.scss       browser frontend (Tailwind + SCSS)
web/app.ts, protocol.ts, types.ts      TypeScript app and protocol core
web/layout.json                        copy of data/layout.json
web/package.json, vite.config.ts       Bun/Vite dev server and static build
web/public/60-ak820.rules              downloadable udev rule
docs/browser.png                       browser UI screenshot
linux/ak820/protocol.py                legacy 17-byte builder
linux/ak820/evision.py                 EVision V2 driver
linux/ak820/hidraw.py                  hidraw enumeration/descriptor parser
linux/ak820/backends.py                protocol selection
linux/ak820/effects.py                 software effects
linux/ak820/screen.py                  desktop capture for the screen effect
linux/ak820/theme.py                   KDE Plasma palette/font detection
linux/ak820/gui.py                     Tk GUI
linux/ak820/__main__.py                CLI
linux/ak820_main.py                    entry point
linux/ak820.desktop                    desktop entry
linux/60-ak820.rules                   udev permissions
linux/install-udev.sh                  rule installer
linux/build-appimage.sh                build script
dist/AJAZZ-AK820-x86_64.AppImage       built app
work/                                  scratch: extracted app, REA, Ghidra,
                                       analysis JSON, smoke tests
```

`work/` is not required to use the tools, but it preserves the analysis inputs
and the REA/Ghidra setup. The large downloads inside it can be deleted.

---

## 13. References & attribution

- **REA** — https://github.com/morluto/rea (npm `rea-agents`), docs under
  `work/rea/docs/`.
- **Ghidra** — https://ghidra-sre.org/ (12.1.4).
- **evision-rgb** — https://github.com/HaritMT25/evision-rgb (MIT). Its
  hardware-verified V2 protocol and key map were used as an independent
  cross-check; see `NOTICE.md`.
- **OpenRGB issue #3874** — a USB capture of another `320F:505B` keyboard
  (Marvo KG980A), referenced by evision-rgb's protocol documentation.
- **USB HID 1.11** — report descriptors, report IDs, `SET_REPORT`.
- **Linux hidraw** — `Documentation/hid/hidraw.rst`, `HIDIOCGRDESC`,
  `HIDIOCGRAWINFO`.
- **DuiLib** — the vendor application's UI library.

The legacy protocol, the installer analysis and the two frontends are this
project's own work. The EVision V2 packet layout and slot map are factual
interface data confirmed on hardware by the evision-rgb project.

---

## 14. Legal / ethical note

Reverse engineering for interoperability of owned hardware is generally
permitted in many jurisdictions, but local law varies. This project does not
distribute firmware, bypass DRM, or enable cheating. It writes only lighting
configuration. Use it on hardware you own, keep a backup of the vendor app, and
do not redistribute the vendor's binaries or assets without permission.
