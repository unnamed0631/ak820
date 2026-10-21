import {
  EFFECTS,
  LEGACY,
  MODES,
  MODE_NAMES,
  V2,
  buildV2,
  clamp255,
  effectLeds,
  legacyFrameReports,
  parseHex,
  scaleChannel,
  toHex,
  v2Checksum,
  v2SlotFrame,
} from "./protocol.js";

const $ = (id) => document.getElementById(id);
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
];

const state = {
  layout: null,
  keys: [],
  ledCount: 116,
  canvas: { width: 474, height: 185 },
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
};

// ------------------------------------------------------------------ helpers
function log(message) {
  const el = $("log");
  const line = `${new Date().toLocaleTimeString()}  ${message}`;
  el.textContent = (el.textContent + "\n" + line)
    .trim()
    .split("\n")
    .slice(-250)
    .join("\n");
  el.scrollTop = el.scrollHeight;
}

function setStatus(text, cls = "") {
  const el = $("status");
  el.textContent = text;
  el.className = "status" + (cls ? " " + cls : "");
}

function luminance(rgb) {
  return (rgb[0] * 299 + rgb[1] * 587 + rgb[2] * 114) / 1000;
}

function brightnessAlpha() {
  return clamp255((Number($("brightness").value) / 100) * 255);
}

function baseArray() {
  return Array.from(
    { length: state.ledCount },
    (_, i) => state.base.get(i) || [0, 0, 0],
  );
}

function reportBytes(report) {
  return (report.items || []).reduce(
    (n, item) => n + (item.reportSize * item.reportCount) / 8,
    0,
  );
}

function reportTotalBytes(report) {
  return reportBytes(report) + (report.reportId ? 1 : 0);
}

// ---------------------------------------------------------------- rendering
async function loadLayout() {
  const response = await fetch("layout.json", { cache: "no-store" });
  if (!response.ok) throw new Error(`layout.json: HTTP ${response.status}`);
  const layout = await response.json();
  state.layout = layout;
  state.keys = layout.keys;
  state.ledCount = layout.led_count;
  state.canvas = layout.canvas;
  state.base = new Map(layout.keys.map((k) => [k.led, [235, 240, 255]]));
  renderKeyboard();
  renderPalette();
  $("backend-label").textContent =
    `${layout.keys.length} keys · ${layout.led_count} legacy LEDs · ${layout.v2.map_size} V2 slots`;
}

function renderKeyboard() {
  const board = $("keyboard");
  board.innerHTML = "";
  const { width, height } = state.canvas;
  for (const key of state.keys) {
    const el = document.createElement("button");
    el.className = "key";
    el.type = "button";
    el.dataset.led = String(key.led);
    el.title = `${key.label} · LED ${key.led} · slot ${key.slot}`;
    el.style.left = `${(key.x / width) * 100}%`;
    el.style.top = `${(key.y / height) * 100}%`;
    el.style.width = `${((key.w - 2) / width) * 100}%`;
    el.style.height = `${((key.h - 2) / height) * 100}%`;
    let label = key.label || key.name;
    if (label === "BackSpace") label = "Bksp";
    else if (label === "CapsLock") label = "Caps";
    else if (label === "Rightshift") label = "RShift";
    else if (label === "Right Ctrl") label = "RCtrl";
    else if (label === "Right Alt") label = "RAlt";
    el.textContent = label.length > 9 ? label.slice(0, 8) + "…" : label;
    el.addEventListener("pointerdown", (event) => {
      event.preventDefault();
      if (event.shiftKey || event.ctrlKey || event.metaKey) {
        toggleSelected(key.led);
        return;
      }
      state.painting = true;
      selectOnly(key.led);
      paintLed(key.led);
      board.setPointerCapture?.(event.pointerId);
    });
    el.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      selectOnly(key.led);
      state.base.set(key.led, [0, 0, 0]);
      updateKeyColour(key.led, [0, 0, 0], true);
    });
    board.appendChild(el);
  }
  board.addEventListener("pointermove", (event) => {
    if (!state.painting) return;
    const el = document
      .elementFromPoint(event.clientX, event.clientY)
      ?.closest(".key");
    if (el && board.contains(el)) {
      const led = Number(el.dataset.led);
      state.selected.add(led);
      paintLed(led);
    }
  });
  board.addEventListener("pointerup", () => (state.painting = false));
  board.addEventListener("pointerleave", () => (state.painting = false));
}

function renderPalette() {
  const palette = $("palette");
  palette.innerHTML = "";
  for (const colour of PALETTE) {
    const b = document.createElement("button");
    b.className = "swatch";
    b.style.background = colour;
    b.title = colour;
    b.addEventListener("click", () => setColour(parseHex(colour)));
    palette.appendChild(b);
  }
}

function keyEl(led) {
  return $("keyboard").querySelector(`.key[data-led="${led}"]`);
}

function updateKeyColour(led, rgb, force = false) {
  const el = keyEl(led);
  if (!el) return;
  const hex = toHex(rgb);
  if (force || el.dataset.colour !== hex) {
    el.dataset.colour = hex;
    el.style.background = hex;
    el.style.color = luminance(rgb) > 150 ? "#0b0d12" : "#f4f6fb";
  }
}

function selectOnly(led) {
  state.selected = new Set([led]);
  refreshSelection();
}

function toggleSelected(led) {
  if (state.selected.has(led)) state.selected.delete(led);
  else state.selected.add(led);
  refreshSelection();
}

function refreshSelection() {
  for (const el of $("keyboard").querySelectorAll(".key")) {
    el.classList.toggle("selected", state.selected.has(Number(el.dataset.led)));
  }
}

function setColour(rgb) {
  state.colour = rgb;
  $("colour").value = toHex(rgb);
  $("hex").value = toHex(rgb);
}

function paintLed(led) {
  if ($("all-keys").checked) {
    for (const key of state.keys) {
      state.base.set(key.led, [...state.colour]);
      updateKeyColour(key.led, state.colour, true);
    }
    return;
  }
  state.base.set(led, [...state.colour]);
  updateKeyColour(led, state.colour, true);
}

function applyColour() {
  const targets = $("all-keys").checked
    ? state.keys.map((k) => k.led)
    : state.selected.size
      ? [...state.selected]
      : state.keys.map((k) => k.led);
  for (const led of targets) {
    state.base.set(led, [...state.colour]);
    updateKeyColour(led, state.colour, true);
  }
  log(`painted ${targets.length} key(s) ${toHex(state.colour)}`);
}

function previewLoop() {
  try {
    const leds = effectLeds(
      $("effect").value,
      performance.now() / 1000,
      baseArray(),
      state.ledCount,
      state.keys,
      Number($("speed").value),
    );
    for (let i = 0; i < leds.length; i++) updateKeyColour(i, leds[i]);
  } finally {
    requestAnimationFrame(previewLoop);
  }
}

// ------------------------------------------------------------------- device
async function connect(showAll = false) {
  if (!navigator.hid) {
    alert(
      "WebHID is not available. Use Chrome, Edge, Opera or another Chromium browser over http://localhost.",
    );
    return;
  }
  try {
    const filters = showAll
      ? [
          { vendorId: V2.vid, productId: V2.pid },
          { vendorId: LEGACY.vid, productId: LEGACY.pid },
        ]
      : [
          // Restrict the picker to the vendor collection.  A bare VID/PID
          // filter also matches the boot-keyboard interface, whose hidraw node
          // Chrome refuses to open ("Failed to open the device.").
          {
            vendorId: V2.vid,
            productId: V2.pid,
            usagePage: V2.usagePage,
            usage: V2.usage,
          },
          { vendorId: LEGACY.vid, productId: LEGACY.pid },
        ];
    if (showAll) {
      log(
        "showing all interfaces; choose the Vendor 0xFF1C / Usage 0x92 entry",
      );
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
    $("connect").disabled = true;
    $("disconnect").disabled = false;
    setStatus("connected", "connected");
    log(
      `opened ${device.productName || "AK820"} (${device.vendorId.toString(16)}:${device.productId.toString(16)})`,
    );
  } catch (error) {
    setStatus("connection failed", "error");
    log(`connect failed: ${error.message || error}`);
  }
}

function showOpenHelp(error) {
  const message = String(error?.message || error);
  const details = $("open-help");
  if (details) details.open = true;
  if (
    /Failed to open|NotAllowed|Security|Access denied|not permitted/i.test(
      message,
    )
  ) {
    alert(
      "Chrome could not open the AK820 hidraw interface.\n\n" +
        "Linux: install web/60-ak820.rules, reload udev, then unplug/replug the keyboard.\n" +
        "Close the AJAZZ app, OpenRGB and SignalRGB first.\n" +
        "Pick the entry whose collection is Vendor 0xFF1C / Usage 0x92.\n\n" +
        message,
    );
  }
}

function identifyDevice(device) {
  const details = {
    vendorId: device.vendorId,
    productId: device.productId,
    productName: device.productName,
    collections: (device.collections || []).map((c) => ({
      usagePage: c.usagePage,
      usage: c.usage,
      outputReports: (c.outputReports || []).map((r) => ({
        reportId: r.reportId,
        bytes: reportBytes(r),
        total: reportTotalBytes(r),
      })),
      inputReports: (c.inputReports || []).map((r) => ({
        reportId: r.reportId,
        bytes: reportBytes(r),
        total: reportTotalBytes(r),
      })),
    })),
  };
  $("device-details").textContent = JSON.stringify(details, null, 2);

  if (device.vendorId === V2.vid && device.productId === V2.pid) {
    const collection = (device.collections || []).find(
      (c) => c.usagePage === V2.usagePage && c.usage === V2.usage,
    );
    state.kind = "v2";
    state.collection = collection || null;
    state.legacyMode = null;
    $("legacy-mode-row").hidden = true;
    $("backend-label").textContent =
      "EVision V2 · 64-byte vendor reports · firmware effects available";
    $("firmware-panel").classList.remove("disabled");
    $("store").disabled = false;
    log(
      `V2 interface: usage 0x${V2.usagePage.toString(16)}/0x${V2.usage.toString(16)}`,
    );
    populateFirmwareModes();
  } else if (
    device.vendorId === LEGACY.vid &&
    device.productId === LEGACY.pid
  ) {
    let report = null;
    for (const c of device.collections || []) {
      for (const r of c.outputReports || []) {
        if (
          reportTotalBytes(r) === 17 &&
          (r.reportId === 0xff || r.reportId === 0)
        ) {
          report = r;
          break;
        }
      }
      if (report) break;
    }
    state.kind = "legacy";
    state.legacyDetected = report && report.reportId === 0 ? "id00" : "idff";
    state.legacyManual = "auto";
    state.legacyMode = state.legacyDetected;
    $("legacy-mode-row").hidden = false;
    $("legacy-mode").value = "auto";
    $("backend-label").textContent =
      `legacy 17-byte reports · ${state.legacyMode === "idff" ? "report ID 0xFF" : "report ID 0"}`;
    $("firmware-panel").classList.add("disabled");
    $("store").disabled = true;
    log(`legacy interface selected (${state.legacyMode}); 108 reports/frame`);
  } else {
    setStatus("unsupported device", "error");
    log("This is not a supported AK820 vendor/product id.");
    return;
  }
  $("device-info").textContent =
    `${device.productName || "AK820"} · ${state.kind.toUpperCase()} protocol` +
    (state.collection
      ? ` · collection 0x${state.collection.usagePage.toString(16)}/0x${state.collection.usage.toString(16)}`
      : "");
}

async function disconnect() {
  await stopStream();
  if (state.device) {
    try {
      await state.device.close();
    } catch (error) {
      log(`close failed: ${error.message || error}`);
    }
  }
  state.device = null;
  state.kind = null;
  state.collection = null;
  state.v2Pending = null;
  $("connect").disabled = false;
  $("disconnect").disabled = true;
  $("firmware-panel").classList.add("disabled");
  $("store").disabled = true;
  $("legacy-mode-row").hidden = true;
  setStatus("disconnected");
  $("device-info").textContent = "No device connected.";
  log("disconnected");
}

function onInputReport(event) {
  if (state.kind !== "v2" || event.reportId !== V2.reportId) return;
  const data = new Uint8Array(
    event.data.buffer,
    event.data.byteOffset,
    event.data.byteLength,
  );
  const resp = new Uint8Array(V2.packet);
  resp[0] = V2.reportId;
  resp.set(data.slice(0, V2.packet - 1), 1);
  const pending = state.v2Pending;
  if (!pending) return;
  if (resp[1] !== pending.pkt[1] || resp[2] !== pending.pkt[2]) return;
  if (
    resp[3] !== pending.pkt[3] ||
    resp[5] !== pending.pkt[5] ||
    resp[6] !== pending.pkt[6]
  )
    return;
  state.v2Pending = null;
  clearTimeout(pending.timeout);
  if (resp[7] !== 0)
    pending.reject(
      new Error(
        `device status 0x${resp[7].toString(16)} for cmd 0x${pending.cmd.toString(16)}`,
      ),
    );
  else pending.resolve(resp);
}

// ---------------------------------------------------------------- V2 transport
function v2Enqueue(fn) {
  const run = state.v2Chain.then(fn, fn);
  state.v2Chain = run.catch(() => {});
  return run;
}

async function v2QueryNow(
  cmd,
  length = 0,
  offset = 0,
  data = new Uint8Array(),
  retries = 2,
) {
  if (!state.device) throw new Error("not connected");
  for (let attempt = 0; attempt <= retries; attempt++) {
    const pkt = buildV2(cmd, length, offset, data);
    const response = await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        state.v2Pending = null;
        reject(new Error(`no reply to cmd 0x${cmd.toString(16)}`));
      }, 800);
      state.v2Pending = { pkt, cmd, resolve, reject, timeout };
      state.device.sendReport(V2.reportId, pkt.slice(1)).catch((error) => {
        state.v2Pending = null;
        clearTimeout(timeout);
        reject(error);
      });
    }).catch((error) => {
      if (attempt === retries) throw error;
      return null;
    });
    if (response) return response;
    log(`retrying cmd 0x${cmd.toString(16)}`);
  }
  throw new Error(`no reply to cmd 0x${cmd.toString(16)}`);
}

function v2Query(
  cmd,
  length = 0,
  offset = 0,
  data = new Uint8Array(),
  retries = 2,
) {
  return v2Enqueue(() => v2QueryNow(cmd, length, offset, data, retries));
}

async function v2ReadBlock(cmd, total, offset = 0) {
  const out = new Uint8Array(total);
  let done = 0;
  while (done < total) {
    const n = Math.min(V2.chunk, total - done);
    const resp = await v2Query(cmd, n, offset + done);
    out.set(resp.slice(8, 8 + n), done);
    done += n;
  }
  return out;
}

async function v2WriteBlock(cmd, data, offset = 0) {
  for (let done = 0; done < data.length; done += V2.chunk) {
    const part = data.slice(done, done + V2.chunk);
    await v2Query(cmd, part.length, offset + done, part);
  }
}

async function v2ReadConfig() {
  return v2ReadBlock(V2.cmd.readConfig, 0x1d, 0);
}

async function v2SetEffect(fields) {
  const cfg = await v2ReadConfig();
  cfg[0] = 0;
  if (fields.mode !== undefined) {
    const mode = MODES[fields.mode];
    if (mode === undefined) throw new Error(`unknown mode ${fields.mode}`);
    cfg[1] = mode;
  }
  if (fields.brightness !== undefined)
    cfg[2] = Math.max(0, Math.min(4, Number(fields.brightness)));
  if (fields.speed !== undefined)
    cfg[3] = Math.max(0, Math.min(4, Number(fields.speed)));
  if (fields.direction !== undefined) cfg[4] = Number(fields.direction) & 0xff;
  if (fields.random !== undefined) cfg[5] = fields.random ? 1 : 0;
  if (fields.color !== undefined) cfg.set(fields.color, 6);
  if (fields.variant !== undefined)
    cfg[18] = Math.max(0, Math.min(3, Number(fields.variant)));
  await v2Query(V2.cmd.begin);
  await v2WriteBlock(V2.cmd.writeConfig, cfg, 0);
  await v2Query(V2.cmd.end);
  const back = await v2ReadConfig();
  if (back.some((v, i) => v !== cfg[i]))
    throw new Error("config readback mismatch");
  return decodeConfig(back);
}

function decodeConfig(cfg) {
  return {
    mode: MODE_NAMES[cfg[1]] || `0x${cfg[1].toString(16)}`,
    modeId: cfg[1],
    brightness: cfg[2],
    speed: cfg[3],
    direction: cfg[4],
    random: Boolean(cfg[5]),
    color: toHex([cfg[6], cfg[7], cfg[8]]),
    colorset: cfg[18],
  };
}

async function v2StoreCustom(frame) {
  const cfg = await v2ReadConfig();
  cfg[0] = 0;
  cfg[1] = MODES.custom;
  cfg[18] = 0;
  await v2Query(V2.cmd.begin);
  await v2WriteBlock(V2.cmd.writeConfig, cfg, 0);
  await v2WriteBlock(V2.cmd.writeCustom, frame, 0);
  await v2Query(V2.cmd.end);
  const backCfg = await v2ReadConfig();
  if (backCfg[1] !== MODES.custom) throw new Error("mode readback mismatch");
  const back = await v2ReadBlock(V2.cmd.readCustom, V2.mapSize * 3, 0);
  if (back.some((v, i) => v !== frame[i]))
    throw new Error("custom colour readback mismatch");
}

async function v2StreamFrame(frame) {
  await v2WriteBlock(V2.cmd.direct, frame, 0);
}

async function v2EndStream() {
  await v2Query(V2.cmd.directEnd, 0, 0);
}

// --------------------------------------------------------------- legacy send
async function sendLegacy(reports) {
  for (let i = 0; i < reports.length; i += 12) {
    await Promise.all(reports.slice(i, i + 12).map(sendLegacyReport));
  }
}

async function sendLegacyReport(report) {
  if (!state.device) throw new Error("not connected");
  if (state.legacyMode === "id00") {
    await state.device.sendReport(0, report);
    return;
  }
  try {
    await state.device.sendReport(LEGACY.reportId, report.slice(1));
  } catch (error) {
    log(
      `report ID 0xFF failed (${error.message || error}); falling back to report ID 0`,
    );
    state.legacyMode = "id00";
    state.legacyManual = "id00";
    const modeSelect = $("legacy-mode");
    if (modeSelect) modeSelect.value = "id00";
    await state.device.sendReport(0, report);
  }
}

// --------------------------------------------------------------------- frames
function currentLeds() {
  return effectLeds(
    $("effect").value,
    performance.now() / 1000,
    baseArray(),
    state.ledCount,
    state.keys,
    Number($("speed").value),
  );
}

async function sendFrameNow() {
  if (!state.device) throw new Error("not connected");
  const leds = currentLeds();
  if (state.kind === "v2") {
    const frame = v2SlotFrame(leds, state.keys, brightnessAlpha());
    await v2StreamFrame(frame);
  } else {
    await sendLegacy(legacyFrameReports(leds, brightnessAlpha()));
  }
}

async function sendOnce() {
  if (!state.device) return alert("Connect the keyboard first.");
  try {
    await sendFrameNow();
    log("sent one frame");
  } catch (error) {
    log(`send failed: ${error.message || error}`);
    alert(`Send failed: ${error.message || error}`);
  }
}

async function storePerKey() {
  if (!state.device) return alert("Connect the keyboard first.");
  if (state.kind !== "v2")
    return alert(
      "Persistent per-key colours are only documented for the V2 revision.",
    );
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
    log(`store failed: ${error.message || error}`);
    alert(`Store failed: ${error.message || error}`);
  }
}

function startStream() {
  if (!state.device) return alert("Connect the keyboard first.");
  if (state.streaming) return;
  state.streaming = true;
  $("stream").textContent = "Stop live streaming";
  setStatus("streaming", "connected");
  const fps = Math.max(1, Math.min(30, Number($("fps").value) || 15));
  const tick = async () => {
    if (!state.streaming) return;
    const start = performance.now();
    try {
      await sendFrameNow();
    } catch (error) {
      log(`stream stopped: ${error.message || error}`);
      stopStream();
      return;
    }
    const delay = Math.max(0, 1000 / fps - (performance.now() - start));
    state.timer = setTimeout(tick, delay);
  };
  tick();
  log(`live streaming at ${fps} fps`);
}

async function stopStream() {
  const was = state.streaming;
  state.streaming = false;
  if (state.timer) clearTimeout(state.timer);
  state.timer = null;
  $("stream").textContent = "Start live streaming";
  if (was) setStatus("connected", "connected");
  if (was && state.kind === "v2" && state.device) {
    try {
      await v2EndStream();
      log("left direct mode");
    } catch (error) {
      log(`direct end failed: ${error.message || error}`);
    }
  }
}

function blackout() {
  for (const key of state.keys) {
    state.base.set(key.led, [0, 0, 0]);
    updateKeyColour(key.led, [0, 0, 0], true);
  }
  sendOnce();
}

// ------------------------------------------------------------------ firmware
function populateFirmwareModes() {
  const select = $("hw-mode");
  if (select.options.length) return;
  for (const name of Object.keys(MODES)) {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = name;
    select.appendChild(option);
  }
  select.value = "normal";
}

async function applyFirmware() {
  if (!state.device) return alert("Connect the keyboard first.");
  if (state.kind !== "v2")
    return alert("Firmware effects are only available on the V2 revision.");
  try {
    const info = await v2SetEffect({
      mode: $("hw-mode").value,
      brightness: Number($("hw-brightness").value),
      speed: Number($("hw-speed").value),
      direction: Number($("hw-direction").value),
      variant: Number($("hw-variant").value),
      random: $("hw-random").checked,
      color: state.colour,
    });
    log(
      `firmware effect: ${info.mode}, brightness ${info.brightness}, speed ${info.speed}, colour ${info.color}`,
    );
  } catch (error) {
    log(`firmware effect failed: ${error.message || error}`);
    alert(`Firmware effect failed: ${error.message || error}`);
  }
}

// ------------------------------------------------------------------ profiles
function saveProfile() {
  const colours = {};
  for (const [led, rgb] of state.base) colours[led] = toHex(rgb);
  const blob = new Blob(
    [JSON.stringify({ model: "ak820", colors: colours }, null, 2)],
    {
      type: "application/json",
    },
  );
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "ak820-profile.json";
  a.click();
  URL.revokeObjectURL(url);
  log("profile downloaded");
}

function loadProfileFile(file) {
  const reader = new FileReader();
  reader.onload = () => {
    try {
      const data = JSON.parse(String(reader.result));
      for (const [led, value] of Object.entries(data.colors || {})) {
        const rgb = parseHex(value);
        state.base.set(Number(led), rgb);
        updateKeyColour(Number(led), rgb, true);
      }
      log(`loaded profile ${file.name}`);
    } catch (error) {
      alert(`Invalid profile: ${error.message || error}`);
    }
  };
  reader.readAsText(file);
}

// --------------------------------------------------------------------- wiring
function wireUi() {
  $("connect").addEventListener("click", () => connect(false));
  $("show-all").addEventListener("click", (event) => {
    event.preventDefault();
    connect(true);
  });
  $("disconnect").addEventListener("click", disconnect);
  $("legacy-mode").addEventListener("change", (event) => {
    state.legacyManual = event.target.value;
    state.legacyMode =
      state.legacyManual === "auto" ? state.legacyDetected : state.legacyManual;
    log(`legacy report mode: ${state.legacyMode}`);
  });
  $("refresh").addEventListener("click", () => {
    if (state.device) identifyDevice(state.device);
    else log("connect the keyboard to inspect its collections");
  });
  $("colour").addEventListener("input", (e) =>
    setColour(parseHex(e.target.value)),
  );
  $("hex").addEventListener("change", (e) => {
    try {
      setColour(parseHex(e.target.value));
    } catch (error) {
      alert("Use a hex colour such as #ff2d55");
    }
  });
  $("apply-colour").addEventListener("click", applyColour);
  $("all-keys").addEventListener("change", () => {});
  $("brightness").addEventListener("input", (e) => {
    $("brightness-value").textContent = `${e.target.value}%`;
  });
  $("speed").addEventListener("input", (e) => {
    $("speed-value").textContent = `${Number(e.target.value).toFixed(1)}×`;
  });
  $("send-once").addEventListener("click", sendOnce);
  $("stream").addEventListener("click", () =>
    state.streaming ? stopStream() : startStream(),
  );
  $("store").addEventListener("click", storePerKey);
  $("blackout").addEventListener("click", blackout);
  $("apply-firmware").addEventListener("click", applyFirmware);
  $("save").addEventListener("click", saveProfile);
  $("load").addEventListener("click", () => $("file").click());
  $("file").addEventListener("change", (e) => {
    if (e.target.files?.[0]) loadProfileFile(e.target.files[0]);
    e.target.value = "";
  });
  setColour([255, 255, 255]);
}

async function main() {
  wireUi();
  $("firmware-panel").classList.add("disabled");
  try {
    await loadLayout();
    log("layout loaded; connect the keyboard to begin");
  } catch (error) {
    log(`layout error: ${error.message || error}`);
    setStatus("layout error", "error");
  }
  requestAnimationFrame(previewLoop);
}

main();
