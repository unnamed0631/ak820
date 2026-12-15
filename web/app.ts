import "./styles/main.scss";
import layoutJson from "./layout.json";
import {
  LEGACY,
  MODES,
  MODE_NAMES,
  V2,
  buildV2,
  clamp255,
  directionLabelsForMode,
  effectLeds,
  FirmwareSim,
  legacyFrameReports,
  parseHex,
  supportsVariant,
  toHex,
  v2SlotFrame,
} from "./protocol";
import type { Bytes, FirmwareConfig, FirmwareFields, LegacyMode, RGB } from "./protocol";
import type { DeviceKind, KeyboardLayout, KeyLayout } from "./types";

const PALETTE = [
  "#ff2d55",
  "#ff7a00",
  "#ffd60a",
  "#34c759",
  "#00d4aa",
  "#00b0ff",
  "#5e5ce6",
  "#bf5af2",
  "#ff4fd8",
  "#ffffff",
  "#b8c0cc",
  "#6b7280",
  "#3a3f4b",
  "#101216",
  "#ff9f0a",
  "#30d158",
] as const;

interface PendingResponse {
  pkt: Bytes;
  cmd: number;
  resolve: (value: Bytes) => void;
  reject: (reason?: unknown) => void;
  timeout: ReturnType<typeof setTimeout>;
}

interface AppState {
  keys: KeyLayout[];
  ledCount: number;
  canvas: KeyboardLayout["canvas"];
  base: Map<number, RGB>;
  selected: Set<number>;
  colour: RGB;
  device: HIDDevice | null;
  kind: DeviceKind | null;
  collection: HIDCollectionInfo | null;
  legacyMode: LegacyMode | null;
  legacyDetected: LegacyMode;
  legacyManual: LegacyMode | "auto";
  streaming: boolean;
  timer: ReturnType<typeof setTimeout> | null;
  v2Chain: Promise<unknown>;
  v2Pending: PendingResponse | null;
  painting: boolean;
  previewSource: "software" | "firmware";
  firmwareEnabled: boolean;
  screenDisplay: RGB;
  screenFrom: RGB;
  screenTarget: RGB;
  screenFadeStart: number;
  screenLastCapture: number;
  screenStream: MediaStream | null;
  screenVideo: HTMLVideoElement | null;
  screenCanvas: HTMLCanvasElement | null;
  firmwareSim: FirmwareSim;
}

interface Profile {
  model?: string;
  colors?: Record<string, string>;
}

function byId<T extends HTMLElement>(id: string): T {
  const element = document.getElementById(id);
  if (!element) throw new Error(`missing #${id}`);
  return element as T;
}

const ui = {
  status: byId<HTMLSpanElement>("status"),
  connect: byId<HTMLButtonElement>("connect"),
  backendLabel: byId<HTMLParagraphElement>("backend-label"),
  selectionReadout: byId<HTMLParagraphElement>("selection-readout"),
  keyboard: byId<HTMLDivElement>("keyboard"),
  deviceInfo: byId<HTMLDivElement>("device-info"),
  refresh: byId<HTMLButtonElement>("refresh"),
  disconnect: byId<HTMLButtonElement>("disconnect"),
  legacyModeRow: byId<HTMLDivElement>("legacy-mode-row"),
  legacyMode: byId<HTMLSelectElement>("legacy-mode"),
  openHelp: byId<HTMLDetailsElement>("open-help"),
  showAll: byId<HTMLAnchorElement>("show-all"),
  deviceDetails: byId<HTMLPreElement>("device-details"),
  colour: byId<HTMLInputElement>("colour"),
  hex: byId<HTMLInputElement>("hex"),
  hexError: byId<HTMLParagraphElement>("hex-error"),
  applyColour: byId<HTMLButtonElement>("apply-colour"),
  palette: byId<HTMLDivElement>("palette"),
  allKeys: byId<HTMLInputElement>("all-keys"),
  brightness: byId<HTMLInputElement>("brightness"),
  brightnessValue: byId<HTMLSpanElement>("brightness-value"),
  effect: byId<HTMLSelectElement>("effect"),
  screenIntervalRow: byId<HTMLDivElement>("screen-interval-row"),
  screenInterval: byId<HTMLInputElement>("screen-interval"),
  speed: byId<HTMLInputElement>("speed"),
  speedValue: byId<HTMLSpanElement>("speed-value"),
  fps: byId<HTMLInputElement>("fps"),
  firmwarePanel: byId<HTMLElement>("firmware-panel"),
  firmwareHint: byId<HTMLParagraphElement>("firmware-hint"),
  hwMode: byId<HTMLSelectElement>("hw-mode"),
  hwBrightness: byId<HTMLInputElement>("hw-brightness"),
  hwSpeed: byId<HTMLInputElement>("hw-speed"),
  hwVariant: byId<HTMLInputElement>("hw-variant"),
  hwRandom: byId<HTMLInputElement>("hw-random"),
  hwDirection: byId<HTMLSelectElement>("hw-direction"),
  applyFirmware: byId<HTMLButtonElement>("apply-firmware"),
  sendOnce: byId<HTMLButtonElement>("send-once"),
  store: byId<HTMLButtonElement>("store"),
  stream: byId<HTMLButtonElement>("stream"),
  blackout: byId<HTMLButtonElement>("blackout"),
  save: byId<HTMLButtonElement>("save"),
  load: byId<HTMLButtonElement>("load"),
  file: byId<HTMLInputElement>("file"),
  log: byId<HTMLPreElement>("log"),
};

const state: AppState = {
  keys: [],
  ledCount: 116,
  canvas: { width: 474, height: 185, origin_x: 100, origin_y: 17 },
  base: new Map(),
  selected: new Set(),
  colour: [255, 255, 255],
  device: null,
  kind: null,
  collection: null,
  legacyMode: "idff",
  legacyDetected: "idff",
  legacyManual: "auto",
  streaming: false,
  timer: null,
  v2Chain: Promise.resolve(),
  v2Pending: null,
  painting: false,
  previewSource: "software",
  firmwareEnabled: false,
  screenDisplay: [0, 0, 0],
  screenFrom: [0, 0, 0],
  screenTarget: [0, 0, 0],
  screenFadeStart: 0,
  screenLastCapture: -Infinity,
  screenStream: null,
  screenVideo: null,
  screenCanvas: null,
  firmwareSim: new FirmwareSim(0),
};

// ------------------------------------------------------------------ helpers
function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function log(message: string): void {
  const line = `${new Date().toLocaleTimeString()}  ${message}`;
  ui.log.textContent = `${ui.log.textContent ?? ""}\n${line}`
    .trim()
    .split("\n")
    .slice(-250)
    .join("\n");
  ui.log.scrollTop = ui.log.scrollHeight;
}

function setStatus(text: string, kind: "" | "connected" | "error" = ""): void {
  ui.status.textContent = text;
  ui.status.classList.toggle("connected", kind === "connected");
  ui.status.classList.toggle("error", kind === "error");
}

function updateFirmwareHint(): void {
  ui.firmwareHint.textContent =
    state.previewSource === "firmware"
      ? "Showing this effect on the preview. Apply to store it on the keyboard."
      : "Stored on the keyboard and keeps running after the browser closes.";
}

function markFirmwarePreview(): void {
  state.previewSource = "firmware";
  updateFirmwareHint();
}

function markSoftwarePreview(): void {
  state.previewSource = "software";
  updateFirmwareHint();
}

function updateHwModeCaps(): void {
  const mode = ui.hwMode.value;
  const labels = directionLabelsForMode(mode);
  const pair = labels ?? (["left → right", "right → left"] as const);
  if (ui.hwDirection.options[0]) ui.hwDirection.options[0].textContent = pair[0];
  if (ui.hwDirection.options[1]) ui.hwDirection.options[1].textContent = pair[1];
  ui.hwDirection.disabled = !state.firmwareEnabled || labels === null;
  ui.hwVariant.disabled = !state.firmwareEnabled || !supportsVariant(mode);
}

function setFirmwareEnabled(enabled: boolean): void {
  state.firmwareEnabled = enabled;
  ui.firmwarePanel.classList.toggle("is-disabled", !enabled);
  ui.firmwarePanel.inert = !enabled;
  for (const control of ui.firmwarePanel.querySelectorAll<
    HTMLInputElement | HTMLSelectElement | HTMLButtonElement
  >("input, select, button")) {
    control.disabled = !enabled;
  }
  ui.store.disabled = !enabled;
  updateHwModeCaps();
  if (!enabled) markSoftwarePreview();
  updateFirmwareHint();
}

function luminance(rgb: RGB): number {
  return (rgb[0] * 299 + rgb[1] * 587 + rgb[2] * 114) / 1000;
}

function brightnessAlpha(): number {
  return clamp255((Number(ui.brightness.value) / 100) * 255);
}

function baseArray(): RGB[] {
  return Array.from({ length: state.ledCount }, (_, index) => state.base.get(index) ?? [0, 0, 0]);
}

function reportBytes(report: HIDReportInfo): number {
  return (report.items ?? []).reduce(
    (total, item) => total + ((item.reportSize ?? 0) * (item.reportCount ?? 0)) / 8,
    0,
  );
}

function reportTotalBytes(report: HIDReportInfo): number {
  return reportBytes(report) + (report.reportId ? 1 : 0);
}

// ---------------------------------------------------------------- rendering
function loadLayout(): void {
  const layout = layoutJson as KeyboardLayout;
  state.keys = layout.keys;
  state.ledCount = layout.led_count;
  state.canvas = layout.canvas;
  state.base = new Map(layout.keys.map((key) => [key.led, [235, 240, 255]]));
  state.firmwareSim = new FirmwareSim(layout.keys.length);
  renderKeyboard();
  renderPalette();
  ui.backendLabel.textContent = `${layout.keys.length} keys · ${layout.led_count} legacy LEDs · ${layout.v2.map_size} V2 slots`;
}

function renderKeyboard(): void {
  ui.keyboard.innerHTML = "";
  const { width, height } = state.canvas;
  for (const key of state.keys) {
    const element = document.createElement("button");
    element.className = "key";
    element.type = "button";
    element.setAttribute("aria-pressed", "false");
    element.dataset.led = String(key.led);
    element.title = `${key.label} · LED ${key.led} · slot ${key.slot}`;
    element.style.left = `${(key.x / width) * 100}%`;
    element.style.top = `${(key.y / height) * 100}%`;
    element.style.width = `${((key.w - 2) / width) * 100}%`;
    element.style.height = `${((key.h - 2) / height) * 100}%`;
    let label = key.label || key.name;
    if (label === "BackSpace") label = "Bksp";
    else if (label === "CapsLock") label = "Caps";
    else if (label === "Rightshift") label = "RShift";
    else if (label === "Right Ctrl") label = "RCtrl";
    else if (label === "Right Alt") label = "RAlt";
    element.textContent = label.length > 9 ? `${label.slice(0, 8)}…` : label;
    element.addEventListener("pointerdown", (event) => {
      event.preventDefault();
      triggerFirmwarePress(key.led);
      if (event.shiftKey || event.ctrlKey || event.metaKey) {
        toggleSelected(key.led);
        return;
      }
      state.painting = true;
      selectOnly(key.led);
      paintLed(key.led);
      ui.keyboard.setPointerCapture(event.pointerId);
    });
    element.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      triggerFirmwarePress(key.led);
      selectOnly(key.led);
      state.base.set(key.led, [0, 0, 0]);
      updateKeyColour(key.led, [0, 0, 0], true);
    });
    ui.keyboard.appendChild(element);
  }
  ui.keyboard.addEventListener("pointermove", (event) => {
    if (!state.painting) return;
    const keyElement = document
      .elementFromPoint(event.clientX, event.clientY)
      ?.closest<HTMLElement>(".key");
    if (keyElement && ui.keyboard.contains(keyElement)) {
      const led = Number(keyElement.dataset.led);
      if (Number.isInteger(led)) {
        state.selected.add(led);
        paintLed(led);
      }
    }
  });
  ui.keyboard.addEventListener("pointerup", () => {
    state.painting = false;
  });
  ui.keyboard.addEventListener("pointerleave", () => {
    state.painting = false;
  });
}

function renderPalette(): void {
  ui.palette.innerHTML = "";
  for (const colour of PALETTE) {
    const swatch = document.createElement("button");
    swatch.className = "swatch";
    swatch.style.background = colour;
    swatch.title = colour;
    swatch.setAttribute("aria-label", `Use colour ${colour}`);
    swatch.type = "button";
    swatch.addEventListener("click", () => setColour(parseHex(colour)));
    ui.palette.appendChild(swatch);
  }
}

function keyEl(led: number): HTMLElement | null {
  return ui.keyboard.querySelector<HTMLElement>(`.key[data-led="${led}"]`);
}

function updateKeyColour(led: number, rgb: RGB, force = false): void {
  const element = keyEl(led);
  if (!element) return;
  const hex = toHex(rgb);
  if (force || element.dataset.colour !== hex) {
    element.dataset.colour = hex;
    element.style.background = hex;
    element.style.color = luminance(rgb) > 150 ? "#0b0d12" : "#f4f6fb";
  }
}

function selectOnly(led: number): void {
  state.selected = new Set([led]);
  refreshSelection();
}

function toggleSelected(led: number): void {
  if (state.selected.has(led)) state.selected.delete(led);
  else state.selected.add(led);
  refreshSelection();
}

function refreshSelection(): void {
  for (const element of ui.keyboard.querySelectorAll<HTMLElement>(".key")) {
    const selected = state.selected.has(Number(element.dataset.led));
    element.classList.toggle("selected", selected);
    element.setAttribute("aria-pressed", String(selected));
  }
  if (state.selected.size === 1) {
    const [led] = state.selected;
    const key = state.keys.find((candidate) => candidate.led === led);
    ui.selectionReadout.textContent = key
      ? `${key.label || key.name} / LED ${key.led} / slot ${key.slot}`
      : `LED ${led}`;
  } else if (state.selected.size > 1) {
    ui.selectionReadout.textContent = `${state.selected.size} keys selected`;
  } else {
    ui.selectionReadout.textContent = "No key selected";
  }
}

function setHexError(message: string | null): void {
  ui.hexError.hidden = message === null;
  ui.hexError.textContent = message ?? "";
  if (message) ui.hex.setAttribute("aria-invalid", "true");
  else ui.hex.removeAttribute("aria-invalid");
}

function setColour(rgb: RGB): void {
  state.colour = rgb;
  ui.colour.value = toHex(rgb);
  ui.hex.value = toHex(rgb);
  setHexError(null);
}

function paintLed(led: number): void {
  if (ui.allKeys.checked) {
    for (const key of state.keys) {
      state.base.set(key.led, [...state.colour]);
      updateKeyColour(key.led, state.colour, true);
    }
    return;
  }
  state.base.set(led, [...state.colour]);
  updateKeyColour(led, state.colour, true);
}

function applyColour(): void {
  const targets = ui.allKeys.checked
    ? state.keys.map((key) => key.led)
    : state.selected.size
      ? [...state.selected]
      : state.keys.map((key) => key.led);
  for (const led of targets) {
    state.base.set(led, [...state.colour]);
    updateKeyColour(led, state.colour, true);
  }
  log(`painted ${targets.length} key(s) ${toHex(state.colour)}`);
}

function blendRgb(from: RGB, to: RGB, alpha: number): RGB {
  const mix = (a: number, b: number) => clamp255(a + (b - a) * alpha);
  return [mix(from[0], to[0]), mix(from[1], to[1]), mix(from[2], to[2])];
}

function updateScreenAverage(now: number): void {
  const video = state.screenVideo;
  const canvas = state.screenCanvas;
  const interval = Math.max(0.1, Math.min(10, Number(ui.screenInterval.value) || 1));
  if (video && canvas && video.readyState >= 2 && now - state.screenLastCapture >= interval) {
    state.screenLastCapture = now;
    const context = canvas.getContext("2d", { willReadFrequently: true });
    if (context) {
      context.drawImage(video, 0, 0, 16, 9);
      const data = context.getImageData(0, 0, 16, 9).data;
      let red = 0;
      let green = 0;
      let blue = 0;
      let count = 0;
      for (let index = 0; index < data.length; index += 4) {
        red += data[index];
        green += data[index + 1];
        blue += data[index + 2];
        count++;
      }
      if (count > 0) {
        const target: RGB = [
          Math.round(red / count),
          Math.round(green / count),
          Math.round(blue / count),
        ];
        if (target.some((channel, index) => channel !== state.screenTarget[index])) {
          state.screenFrom = [...state.screenDisplay];
          state.screenTarget = target;
          state.screenFadeStart = now;
        }
      }
    }
  }
  const fade = Math.max(0.3, Math.min(1, interval));
  const alpha = Math.max(0, Math.min(1, (now - state.screenFadeStart) / fade));
  if (alpha >= 1) {
    state.screenDisplay = [...state.screenTarget];
    state.screenFrom = [...state.screenTarget];
  } else {
    state.screenDisplay = blendRgb(state.screenFrom, state.screenTarget, alpha);
  }
}

async function startScreenCapture(): Promise<void> {
  if (state.screenStream) return;
  if (!navigator.mediaDevices?.getDisplayMedia) {
    log("screen capture is not supported in this browser");
    ui.effect.value = "static";
    syncEffectControls();
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getDisplayMedia({
      video: { frameRate: { ideal: 5 }, width: { ideal: 320 }, height: { ideal: 180 } },
      audio: false,
    });
    if (ui.effect.value !== "screen") {
      for (const track of stream.getTracks()) track.stop();
      return;
    }
    const video = document.createElement("video");
    video.srcObject = stream;
    video.muted = true;
    video.playsInline = true;
    await video.play();
    state.screenStream = stream;
    state.screenVideo = video;
    state.screenCanvas ??= document.createElement("canvas");
    state.screenCanvas.width = 16;
    state.screenCanvas.height = 9;
    state.screenLastCapture = -Infinity;
    stream.getVideoTracks()[0]?.addEventListener("ended", () => {
      stopScreenCapture();
      if (ui.effect.value === "screen") {
        ui.effect.value = "static";
        syncEffectControls();
        log("screen capture stopped");
      }
    });
    log("screen capture started");
  } catch (error) {
    log(`screen capture failed: ${errorMessage(error)}`);
    if (ui.effect.value === "screen") {
      ui.effect.value = "static";
      syncEffectControls();
    }
  }
}

function stopScreenCapture(): void {
  state.screenStream?.getTracks().forEach((track) => track.stop());
  state.screenStream = null;
  if (state.screenVideo) {
    state.screenVideo.srcObject = null;
    state.screenVideo = null;
  }
}

function syncEffectControls(): void {
  const screen = ui.effect.value === "screen";
  ui.screenIntervalRow.hidden = !screen;
  if (screen) void startScreenCapture();
  else stopScreenCapture();
}

function previewLoop(): void {
  try {
    const now = performance.now() / 1000;
    let leds: RGB[];
    if (state.previewSource === "firmware") {
      leds = state.firmwareSim.render(
        ui.hwMode.value,
        now,
        state.keys,
        state.ledCount,
        state.colour,
        Number(ui.hwBrightness.value),
        Number(ui.hwSpeed.value),
        Number(ui.hwDirection.value),
        Number(ui.hwVariant.value),
        ui.hwRandom.checked,
        baseArray(),
      );
    } else if (ui.effect.value === "screen") {
      updateScreenAverage(now);
      leds = Array.from({ length: state.ledCount }, (): RGB => [...state.screenDisplay]);
    } else {
      leds = effectLeds(
        ui.effect.value,
        now,
        baseArray(),
        state.ledCount,
        state.keys,
        Number(ui.speed.value),
      );
    }
    for (let index = 0; index < leds.length; index++) updateKeyColour(index, leds[index]);
  } finally {
    requestAnimationFrame(previewLoop);
  }
}

// ------------------------------------------------------------------- device
async function connect(showAll = false): Promise<void> {
  if (!navigator.hid) {
    alert(
      "WebHID is not available. Use Chrome, Edge, Opera or another Chromium browser over http://localhost.",
    );
    return;
  }
  try {
    const filters: HIDDeviceFilter[] = showAll
      ? [
          { vendorId: V2.vid, productId: V2.pid },
          { vendorId: LEGACY.vid, productId: LEGACY.pid },
        ]
      : [
          // Restrict the picker to the vendor collection. A bare VID/PID filter
          // also matches the boot-keyboard interface, whose hidraw node Chrome
          // refuses to open ("Failed to open the device.").
          {
            vendorId: V2.vid,
            productId: V2.pid,
            usagePage: V2.usagePage,
            usage: V2.usage,
          },
          { vendorId: LEGACY.vid, productId: LEGACY.pid },
        ];
    if (showAll) {
      log("showing all interfaces; choose the Vendor 0xFF1C / Usage 0x92 entry");
    }
    const [device] = await navigator.hid.requestDevice({ filters });
    if (!device) return;
    try {
      await device.open();
    } catch (error) {
      showOpenHelp(error);
      throw error;
    }
    state.device = device;
    device.addEventListener("inputreport", onInputReport);
    identifyDevice(device);
    ui.connect.hidden = true;
    ui.connect.disabled = true;
    ui.disconnect.disabled = false;
    setStatus("connected", "connected");
    log(
      `opened ${device.productName || "AK820"} (${device.vendorId.toString(16)}:${device.productId.toString(16)})`,
    );
  } catch (error) {
    setStatus("connection failed", "error");
    log(`connect failed: ${errorMessage(error)}`);
  }
}

function showOpenHelp(error: unknown): void {
  const message = errorMessage(error);
  ui.openHelp.open = true;
  if (/Failed to open|NotAllowed|Security|Access denied|not permitted/i.test(message)) {
    alert(
      "Chrome could not open the AK820 hidraw interface.\n\n" +
        "Linux: install the downloaded 60-ak820.rules, reload udev, then unplug/replug the keyboard.\n" +
        "Close the AJAZZ app, OpenRGB and SignalRGB first.\n" +
        "Pick the entry whose collection is Vendor 0xFF1C / Usage 0x92.\n\n" +
        message,
    );
  }
}

function identifyDevice(device: HIDDevice): void {
  const collections = device.collections ?? [];
  const details = {
    vendorId: device.vendorId,
    productId: device.productId,
    productName: device.productName,
    collections: collections.map((collection) => ({
      usagePage: collection.usagePage,
      usage: collection.usage,
      outputReports: (collection.outputReports ?? []).map((report) => ({
        reportId: report.reportId,
        bytes: reportBytes(report),
        total: reportTotalBytes(report),
      })),
      inputReports: (collection.inputReports ?? []).map((report) => ({
        reportId: report.reportId,
        bytes: reportBytes(report),
        total: reportTotalBytes(report),
      })),
    })),
  };
  ui.deviceDetails.textContent = JSON.stringify(details, null, 2);

  if (device.vendorId === V2.vid && device.productId === V2.pid) {
    const collection = collections.find(
      (candidate) => candidate.usagePage === V2.usagePage && candidate.usage === V2.usage,
    );
    state.kind = "v2";
    state.collection = collection ?? null;
    state.legacyMode = null;
    ui.legacyModeRow.hidden = true;
    ui.backendLabel.textContent = "EVision V2, 64-byte vendor reports. Firmware effects available.";
    setFirmwareEnabled(true);
    log(`V2 interface: usage 0x${V2.usagePage.toString(16)}/0x${V2.usage.toString(16)}`);
    populateFirmwareModes();
  } else if (device.vendorId === LEGACY.vid && device.productId === LEGACY.pid) {
    let report: HIDReportInfo | null = null;
    search: for (const collection of collections) {
      for (const candidate of collection.outputReports ?? []) {
        if (
          reportTotalBytes(candidate) === 17 &&
          (candidate.reportId === 0xff || candidate.reportId === 0)
        ) {
          report = candidate;
          break search;
        }
      }
    }
    state.kind = "legacy";
    state.legacyDetected = report?.reportId === 0 ? "id00" : "idff";
    state.legacyManual = "auto";
    state.legacyMode = state.legacyDetected;
    ui.legacyModeRow.hidden = false;
    ui.legacyMode.value = "auto";
    ui.backendLabel.textContent = `legacy 17-byte reports · ${state.legacyMode === "idff" ? "report ID 0xFF" : "report ID 0"}`;
    setFirmwareEnabled(false);
    log(`legacy interface selected (${state.legacyMode}); 108 reports/frame`);
  } else {
    setStatus("unsupported device", "error");
    log("This is not a supported AK820 vendor/product id.");
    return;
  }
  ui.deviceInfo.textContent =
    `${device.productName || "AK820"} · ${state.kind.toUpperCase()} protocol` +
    (state.collection
      ? ` · collection 0x${state.collection.usagePage?.toString(16) ?? "?"}/0x${state.collection.usage?.toString(16) ?? "?"}`
      : "");
}

async function disconnect(): Promise<void> {
  await stopStream();
  if (state.device) {
    try {
      await state.device.close();
    } catch (error) {
      log(`close failed: ${errorMessage(error)}`);
    }
  }
  state.device = null;
  state.kind = null;
  state.collection = null;
  state.v2Pending = null;
  ui.connect.hidden = false;
  ui.connect.disabled = false;
  ui.disconnect.disabled = true;
  setFirmwareEnabled(false);
  ui.legacyModeRow.hidden = true;
  setStatus("disconnected");
  ui.deviceInfo.textContent = "No device connected.";
  log("disconnected");
}

function onInputReport(event: HIDInputReportEvent): void {
  if (state.kind !== "v2" || event.reportId !== V2.reportId) return;
  const data = new Uint8Array(event.data.buffer, event.data.byteOffset, event.data.byteLength);
  const resp = new Uint8Array(V2.packet);
  resp[0] = V2.reportId;
  resp.set(data.slice(0, V2.packet - 1), 1);
  const pending = state.v2Pending;
  if (!pending) return;
  if (resp[1] !== pending.pkt[1] || resp[2] !== pending.pkt[2]) return;
  if (resp[3] !== pending.pkt[3] || resp[5] !== pending.pkt[5] || resp[6] !== pending.pkt[6])
    return;
  state.v2Pending = null;
  clearTimeout(pending.timeout);
  if (resp[7] !== 0) {
    pending.reject(
      new Error(`device status 0x${resp[7].toString(16)} for cmd 0x${pending.cmd.toString(16)}`),
    );
  } else {
    pending.resolve(resp);
  }
}

// ---------------------------------------------------------------- V2 transport
function v2Enqueue<T>(fn: () => Promise<T>): Promise<T> {
  const run = state.v2Chain.then(fn, fn);
  state.v2Chain = run.catch(() => undefined);
  return run;
}

async function v2QueryNow(
  cmd: number,
  length = 0,
  offset = 0,
  data: Uint8Array = new Uint8Array(),
  retries = 2,
): Promise<Bytes> {
  const device = state.device;
  if (!device) throw new Error("not connected");
  for (let attempt = 0; attempt <= retries; attempt++) {
    const pkt = buildV2(cmd, length, offset, data);
    const response = await new Promise<Bytes>((resolve, reject) => {
      const timeout = setTimeout(() => {
        state.v2Pending = null;
        reject(new Error(`no reply to cmd 0x${cmd.toString(16)}`));
      }, 800);
      state.v2Pending = { pkt, cmd, resolve, reject, timeout };
      device.sendReport(V2.reportId, pkt.slice(1)).catch((error: unknown) => {
        state.v2Pending = null;
        clearTimeout(timeout);
        reject(error);
      });
    }).catch((error: unknown) => {
      if (attempt === retries) throw error;
      return null;
    });
    if (response) return response;
    log(`retrying cmd 0x${cmd.toString(16)}`);
  }
  throw new Error(`no reply to cmd 0x${cmd.toString(16)}`);
}

function v2Query(
  cmd: number,
  length = 0,
  offset = 0,
  data: Uint8Array = new Uint8Array(),
  retries = 2,
): Promise<Bytes> {
  return v2Enqueue(() => v2QueryNow(cmd, length, offset, data, retries));
}

async function v2ReadBlock(cmd: number, total: number, offset = 0): Promise<Bytes> {
  const out = new Uint8Array(total);
  let done = 0;
  while (done < total) {
    const n = Math.min(V2.chunk, total - done);
    const response = await v2Query(cmd, n, offset + done);
    out.set(response.slice(8, 8 + n), done);
    done += n;
  }
  return out;
}

async function v2WriteBlock(cmd: number, data: Bytes, offset = 0): Promise<void> {
  for (let done = 0; done < data.length; done += V2.chunk) {
    const part = data.slice(done, done + V2.chunk);
    await v2Query(cmd, part.length, offset + done, part);
  }
}

async function v2ReadConfig(): Promise<Bytes> {
  return v2ReadBlock(V2.cmd.readConfig, 0x1d, 0);
}

async function v2SetEffect(fields: FirmwareFields): Promise<FirmwareConfig> {
  const config = await v2ReadConfig();
  config[0] = 0;
  if (fields.mode !== undefined) {
    const mode = MODES[fields.mode as keyof typeof MODES];
    if (mode === undefined) throw new Error(`unknown mode ${fields.mode}`);
    config[1] = mode;
  }
  if (fields.brightness !== undefined) {
    config[2] = Math.max(0, Math.min(4, Number(fields.brightness)));
  }
  if (fields.speed !== undefined) {
    config[3] = Math.max(0, Math.min(4, Number(fields.speed)));
  }
  if (fields.direction !== undefined) config[4] = Number(fields.direction) & 0xff;
  if (fields.random !== undefined) config[5] = fields.random ? 1 : 0;
  if (fields.color !== undefined) config.set(fields.color, 6);
  if (fields.variant !== undefined) {
    config[18] = Math.max(0, Math.min(3, Number(fields.variant)));
  }
  await v2Query(V2.cmd.begin);
  await v2WriteBlock(V2.cmd.writeConfig, config, 0);
  await v2Query(V2.cmd.end);
  const back = await v2ReadConfig();
  if (back.some((value, index) => value !== config[index])) {
    throw new Error("config readback mismatch");
  }
  return decodeConfig(back);
}

function decodeConfig(config: Uint8Array): FirmwareConfig {
  return {
    mode: MODE_NAMES[config[1]] || `0x${config[1].toString(16)}`,
    modeId: config[1],
    brightness: config[2],
    speed: config[3],
    direction: config[4],
    random: Boolean(config[5]),
    color: toHex([config[6], config[7], config[8]]),
    colorset: config[18],
  };
}

async function v2StoreCustom(frame: Bytes): Promise<void> {
  const config = await v2ReadConfig();
  config[0] = 0;
  config[1] = MODES.custom;
  config[18] = 0;
  await v2Query(V2.cmd.begin);
  await v2WriteBlock(V2.cmd.writeConfig, config, 0);
  await v2WriteBlock(V2.cmd.writeCustom, frame, 0);
  await v2Query(V2.cmd.end);
  const backConfig = await v2ReadConfig();
  if (backConfig[1] !== MODES.custom) throw new Error("mode readback mismatch");
  const back = await v2ReadBlock(V2.cmd.readCustom, V2.mapSize * 3, 0);
  if (back.some((value, index) => value !== frame[index])) {
    throw new Error("custom colour readback mismatch");
  }
}

async function v2StreamFrame(frame: Bytes): Promise<void> {
  await v2WriteBlock(V2.cmd.direct, frame, 0);
}

async function v2EndStream(): Promise<void> {
  await v2Query(V2.cmd.directEnd, 0, 0);
}

// --------------------------------------------------------------- legacy send
async function sendLegacy(reports: Bytes[]): Promise<void> {
  for (let index = 0; index < reports.length; index += 12) {
    await Promise.all(reports.slice(index, index + 12).map(sendLegacyReport));
  }
}

async function sendLegacyReport(report: Bytes): Promise<void> {
  const device = state.device;
  if (!device) throw new Error("not connected");
  if (state.legacyMode === "id00") {
    await device.sendReport(0, report);
    return;
  }
  try {
    await device.sendReport(LEGACY.reportId, report.slice(1));
  } catch (error) {
    log(`report ID 0xFF failed (${errorMessage(error)}); falling back to report ID 0`);
    state.legacyMode = "id00";
    state.legacyManual = "id00";
    ui.legacyMode.value = "id00";
    await device.sendReport(0, report);
  }
}

// --------------------------------------------------------------------- frames
function currentLeds(): RGB[] {
  if (ui.effect.value === "screen") {
    return Array.from({ length: state.ledCount }, (): RGB => [...state.screenDisplay]);
  }
  return effectLeds(
    ui.effect.value,
    performance.now() / 1000,
    baseArray(),
    state.ledCount,
    state.keys,
    Number(ui.speed.value),
  );
}

async function sendFrameNow(): Promise<void> {
  if (!state.device) throw new Error("not connected");
  const leds = currentLeds();
  if (state.kind === "v2") {
    const frame = v2SlotFrame(leds, state.keys, brightnessAlpha());
    await v2StreamFrame(frame);
  } else {
    await sendLegacy(legacyFrameReports(leds, brightnessAlpha()));
  }
}

async function sendOnce(): Promise<void> {
  if (!state.device) {
    alert("Connect the keyboard first.");
    return;
  }
  try {
    await sendFrameNow();
    log("sent one frame");
  } catch (error) {
    log(`send failed: ${errorMessage(error)}`);
    alert(`Send failed: ${errorMessage(error)}`);
  }
}

async function storePerKey(): Promise<void> {
  if (!state.device) {
    alert("Connect the keyboard first.");
    return;
  }
  if (state.kind !== "v2") {
    alert("Persistent per-key colours are only documented for the V2 revision.");
    return;
  }
  if (
    !confirm(
      "Store the painted colours in the keyboard's custom memory? This is the same 384-byte area the official app writes.",
    )
  ) {
    return;
  }
  try {
    const leds = baseArray();
    const frame = v2SlotFrame(leds, state.keys, 255);
    await v2StoreCustom(frame);
    log("stored per-key colours and verified the readback");
  } catch (error) {
    log(`store failed: ${errorMessage(error)}`);
    alert(`Store failed: ${errorMessage(error)}`);
  }
}

function startStream(): void {
  if (!state.device) {
    alert("Connect the keyboard first.");
    return;
  }
  if (state.streaming) return;
  state.streaming = true;
  ui.stream.textContent = "Stop live streaming";
  setStatus("streaming", "connected");
  const fps = Math.max(1, Math.min(30, Number(ui.fps.value) || 15));
  const tick = async (): Promise<void> => {
    if (!state.streaming) return;
    const start = performance.now();
    try {
      await sendFrameNow();
    } catch (error) {
      log(`stream stopped: ${errorMessage(error)}`);
      void stopStream();
      return;
    }
    const delay = Math.max(0, 1000 / fps - (performance.now() - start));
    state.timer = setTimeout(tick, delay);
  };
  void tick();
  log(`live streaming at ${fps} fps`);
}

async function stopStream(): Promise<void> {
  const wasStreaming = state.streaming;
  state.streaming = false;
  if (state.timer) clearTimeout(state.timer);
  state.timer = null;
  ui.stream.textContent = "Start live streaming";
  if (wasStreaming) setStatus("connected", "connected");
  if (wasStreaming && state.kind === "v2" && state.device) {
    try {
      await v2EndStream();
      log("left direct mode");
    } catch (error) {
      log(`direct end failed: ${errorMessage(error)}`);
    }
  }
}

function blackout(): void {
  for (const key of state.keys) {
    state.base.set(key.led, [0, 0, 0]);
    updateKeyColour(key.led, [0, 0, 0], true);
  }
  void sendOnce();
}

// ------------------------------------------------------------------ firmware
function triggerFirmwarePress(led: number): void {
  if (state.previewSource !== "firmware") return;
  state.firmwareSim.press(led, performance.now() / 1000, state.keys);
}

function keyLabelFromEvent(event: KeyboardEvent): string | null {
  if (event.key.length === 1) return event.key.toUpperCase();
  switch (event.key) {
    case "Escape":
      return "Esc";
    case "Backspace":
      return "BackSpace";
    case "CapsLock":
      return "CapsLock";
    case "PageUp":
      return "PageUp";
    case "PageDown":
      return "PageDown";
    case "ArrowUp":
      return "Up";
    case "ArrowDown":
      return "Down";
    case "ArrowLeft":
      return "Left";
    case "ArrowRight":
      return "Right";
    case "Enter":
      return "Enter";
    case " ":
      return "Space";
    case "Delete":
      return "Delete";
    case "Home":
      return "Home";
    case "End":
      return "End";
    case "Tab":
      return "Tab";
    case "Shift":
      return "Shift";
    case "Control":
      return "Ctrl";
    case "Alt":
      return "Alt";
    case "Meta":
      return "Win";
    default:
      return event.key;
  }
}

function populateFirmwareModes(): void {
  if (ui.hwMode.options.length) return;
  for (const name of Object.keys(MODES)) {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = name;
    ui.hwMode.appendChild(option);
  }
  ui.hwMode.value = "normal";
  updateHwModeCaps();
}

async function applyFirmware(): Promise<void> {
  if (!state.device) {
    alert("Connect the keyboard first.");
    return;
  }
  if (state.kind !== "v2") {
    alert("Firmware effects are only available on the V2 revision.");
    return;
  }
  markFirmwarePreview();
  try {
    const info = await v2SetEffect({
      mode: ui.hwMode.value,
      brightness: Number(ui.hwBrightness.value),
      speed: Number(ui.hwSpeed.value),
      direction: Number(ui.hwDirection.value),
      variant: Number(ui.hwVariant.value),
      random: ui.hwRandom.checked,
      color: state.colour,
    });
    log(
      `firmware effect: ${info.mode}, brightness ${info.brightness}, speed ${info.speed}, colour ${info.color}`,
    );
  } catch (error) {
    log(`firmware effect failed: ${errorMessage(error)}`);
    alert(`Firmware effect failed: ${errorMessage(error)}`);
  }
}

// ------------------------------------------------------------------ profiles
function saveProfile(): void {
  const colors: Record<number, string> = {};
  for (const [led, rgb] of state.base) colors[led] = toHex(rgb);
  const blob = new Blob([JSON.stringify({ model: "ak820", colors }, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = "ak820-profile.json";
  anchor.click();
  URL.revokeObjectURL(url);
  log("profile downloaded");
}

function loadProfileFile(file: File): void {
  const reader = new FileReader();
  reader.onload = () => {
    try {
      if (typeof reader.result !== "string") throw new Error("could not read profile file");
      const data = JSON.parse(reader.result) as Profile;
      for (const [led, value] of Object.entries(data.colors ?? {})) {
        const rgb = parseHex(value);
        state.base.set(Number(led), rgb);
        updateKeyColour(Number(led), rgb, true);
      }
      log(`loaded profile ${file.name}`);
    } catch (error) {
      alert(`Invalid profile: ${errorMessage(error)}`);
    }
  };
  reader.readAsText(file);
}

// --------------------------------------------------------------------- wiring
function wireUi(): void {
  ui.connect.addEventListener("click", () => void connect(false));
  ui.showAll.addEventListener("click", (event) => {
    event.preventDefault();
    void connect(true);
  });
  ui.disconnect.addEventListener("click", () => void disconnect());
  ui.legacyMode.addEventListener("change", () => {
    const value = ui.legacyMode.value;
    state.legacyManual = value === "id00" || value === "idff" ? value : "auto";
    state.legacyMode = state.legacyManual === "auto" ? state.legacyDetected : state.legacyManual;
    log(`legacy report mode: ${state.legacyMode}`);
  });
  ui.refresh.addEventListener("click", () => {
    if (state.device) identifyDevice(state.device);
    else log("connect the keyboard to inspect its collections");
  });
  ui.colour.addEventListener("input", () => setColour(parseHex(ui.colour.value)));
  ui.hex.addEventListener("input", () => {
    if (ui.hexError.hidden) return;
    try {
      parseHex(ui.hex.value);
      setHexError(null);
    } catch {
      // Keep the message visible until the value parses.
    }
  });
  ui.hex.addEventListener("change", () => {
    try {
      setColour(parseHex(ui.hex.value));
    } catch {
      setHexError("Use a 6-digit hex colour such as #ff2d55.");
      ui.hex.focus();
    }
  });
  ui.applyColour.addEventListener("click", applyColour);
  ui.brightness.addEventListener("input", () => {
    ui.brightnessValue.textContent = `${ui.brightness.value}%`;
  });
  ui.speed.addEventListener("input", () => {
    ui.speedValue.textContent = `${Number(ui.speed.value).toFixed(1)}×`;
  });
  ui.brightnessValue.textContent = `${ui.brightness.value}%`;
  ui.speedValue.textContent = `${Number(ui.speed.value).toFixed(1)}×`;
  ui.effect.addEventListener("change", () => {
    markSoftwarePreview();
    syncEffectControls();
  });
  ui.screenInterval.addEventListener("change", () => {
    const value = Math.max(0.1, Math.min(10, Number(ui.screenInterval.value) || 1));
    ui.screenInterval.value = String(value);
    state.screenLastCapture = -Infinity;
  });
  ui.hwMode.addEventListener("change", () => {
    updateHwModeCaps();
    markFirmwarePreview();
  });
  for (const control of [ui.hwBrightness, ui.hwSpeed, ui.hwVariant]) {
    control.addEventListener("input", markFirmwarePreview);
  }
  ui.hwRandom.addEventListener("change", markFirmwarePreview);
  ui.hwDirection.addEventListener("change", markFirmwarePreview);
  window.addEventListener("keydown", (event) => {
    if (state.previewSource !== "firmware" || event.repeat) return;
    const target = event.target as HTMLElement | null;
    if (target && ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName)) return;
    const label = keyLabelFromEvent(event);
    if (!label) return;
    const lower = label.toLowerCase();
    const key = state.keys.find((candidate) =>
      label.length === 1 ? candidate.label.toLowerCase() === lower : candidate.label === label,
    );
    if (key) triggerFirmwarePress(key.led);
  });
  ui.sendOnce.addEventListener("click", () => void sendOnce());
  ui.stream.addEventListener("click", () => {
    if (state.streaming) void stopStream();
    else startStream();
  });
  ui.store.addEventListener("click", () => void storePerKey());
  ui.blackout.addEventListener("click", blackout);
  ui.applyFirmware.addEventListener("click", () => void applyFirmware());
  ui.save.addEventListener("click", saveProfile);
  ui.load.addEventListener("click", () => ui.file.click());
  ui.file.addEventListener("change", () => {
    const file = ui.file.files?.[0];
    if (file) loadProfileFile(file);
    ui.file.value = "";
  });
  setFirmwareEnabled(false);
  ui.screenIntervalRow.hidden = ui.effect.value !== "screen";
  updateFirmwareHint();
  setColour([255, 255, 255]);
  refreshSelection();
}

function main(): void {
  wireUi();
  try {
    loadLayout();
    log("layout loaded; connect the keyboard to begin");
  } catch (error) {
    log(`layout error: ${errorMessage(error)}`);
    setStatus("layout error", "error");
  }
  requestAnimationFrame(previewLoop);
}

main();
