/**
 * AK820 protocol and effect core.
 *
 * Two protocols are implemented:
 *  - legacy: the 17-byte output reports recovered from the 2023 installer
 *    (0C45:1007 revision)
 *  - v2: the EVision V2 64-byte vendor reports used by the wired AK820
 *    (320F:505B, firmware V0103)
 *
 * The byte layouts here are mirrored by linux/ak820/protocol.py and
 * linux/ak820/evision.py. See AGENT.md.
 */

export type RGB = [number, number, number];
export type Bytes = Uint8Array<ArrayBuffer>;
export type LegacyMode = "idff" | "id00";

export interface KeySlot {
  led: number;
  slot: number;
}

export interface PositionedKey {
  led: number;
  x: number;
  y: number;
  w: number;
  h: number;
  slot?: number;
  label?: string;
}

export interface FirmwareFields {
  mode?: string;
  brightness?: number;
  speed?: number;
  direction?: number;
  random?: boolean;
  color?: ArrayLike<number>;
  variant?: number;
}

export interface FirmwareConfig {
  mode: string;
  modeId: number;
  brightness: number;
  speed: number;
  direction: number;
  random: boolean;
  color: string;
  colorset: number;
}

export const LEGACY = {
  vid: 0x0c45,
  pid: 0x1007,
  reportId: 0xff,
  reportLen: 17,
  groupSize: 13,
  banks: [0x22, 0x44],
  channelCmds: [0xaa, 0xab, 0xac],
  maxChannel: 0xf7,
} as const;

export const V2 = {
  vid: 0x320f,
  pid: 0x505b,
  usagePage: 0xff1c,
  usage: 0x92,
  reportId: 0x04,
  packet: 64,
  chunk: 0x38,
  mapSize: 128,
  colorsets: 3,
  cmd: {
    begin: 0x01,
    end: 0x02,
    readCaps: 0x03,
    readConfig: 0x05,
    writeConfig: 0x06,
    readKeymap: 0x07,
    readCustom: 0x0a,
    writeCustom: 0x0b,
    direct: 0x12,
    directEnd: 0x13,
    read1b: 0x1b,
  },
} as const;

export const MODES = {
  corrugated: 0x01,
  cloud: 0x02,
  serpentine: 0x03,
  spectrum: 0x04,
  breath: 0x05,
  normal: 0x06,
  reaction: 0x07,
  ripples: 0x08,
  traverse: 0x09,
  stars: 0x0a,
  flowers: 0x0b,
  roll: 0x0c,
  wave: 0x0d,
  cartoon: 0x0e,
  rain: 0x0f,
  scan: 0x10,
  surmount: 0x11,
  speed: 0x12,
  custom: 0x14,
} as const;

export const MODE_NAMES = Object.fromEntries(
  Object.entries(MODES).map(([name, id]) => [id, name]),
) as Record<number, string>;

export const EFFECTS = ["static", "rainbow", "wave", "breathe", "scan", "off"] as const;
export type EffectName = (typeof EFFECTS)[number];

export function isEffect(value: string): value is EffectName {
  return (EFFECTS as readonly string[]).includes(value);
}

const DIRECTION_LABELS: Record<number, readonly [string, string]> = {
  0x03: ["Clockwise", "Anticlockwise"],
  0x0c: ["Top to bottom", "Bottom to top"],
  0x12: ["Outside in", "Inside out"],
};

export function directionLabelsForMode(mode: string): readonly [string, string] | null {
  const id = MODES[mode as keyof typeof MODES];
  return id === undefined ? null : (DIRECTION_LABELS[id] ?? null);
}

export function supportsVariant(mode: string): boolean {
  return mode === "surmount";
}

export function clamp255(v: number): number {
  return Math.max(0, Math.min(255, Math.round(v)));
}

export function scaleChannel(value: number, brightness: number): number {
  const v = Math.max(0, Math.min(255, Math.round(value)));
  const a = Math.max(0, Math.min(255, Math.round(brightness)));
  return Math.min(LEGACY.maxChannel, (v * a) >> 8);
}

export function parseHex(value: string): RGB {
  let s = String(value).trim().replace(/^#/, "");
  if (s.length === 3)
    s = s
      .split("")
      .map((c) => c + c)
      .join("");
  if (!/^[0-9a-fA-F]{6}$/.test(s)) throw new Error("expected RRGGBB");
  return [parseInt(s.slice(0, 2), 16), parseInt(s.slice(2, 4), 16), parseInt(s.slice(4, 6), 16)];
}

export function toHex(rgb: readonly number[]): string {
  return "#" + rgb.map((c) => clamp255(c).toString(16).padStart(2, "0")).join("");
}

export function hsvToRgb(h: number, s: number, v: number): RGB {
  const hh = (((h % 360) + 360) % 360) / 60;
  const c = v * s;
  const x = c * (1 - Math.abs((hh % 2) - 1));
  const m = v - c;
  let r = 0;
  let g = 0;
  let b = 0;
  if (hh < 1) [r, g, b] = [c, x, 0];
  else if (hh < 2) [r, g, b] = [x, c, 0];
  else if (hh < 3) [r, g, b] = [0, c, x];
  else if (hh < 4) [r, g, b] = [0, x, c];
  else if (hh < 5) [r, g, b] = [x, 0, c];
  else [r, g, b] = [c, 0, x];
  return [clamp255((r + m) * 255), clamp255((g + m) * 255), clamp255((b + m) * 255)];
}

// ---------------------------------------------------------------- legacy
export function legacyReport(
  bank: number,
  cmd: number,
  data: readonly number[] | Uint8Array,
): Bytes {
  const buf = new Uint8Array(LEGACY.reportLen);
  buf[0] = LEGACY.reportId;
  buf[1] = bank;
  buf[2] = cmd;
  buf[3] = 0;
  buf.set(data.slice(0, 7), 4);
  return buf;
}

export function legacyGroupReports(leds: readonly RGB[], brightness = 255): Bytes[] {
  const group: RGB[] = leds
    .slice(0, LEGACY.groupSize)
    .map((colour): RGB => [colour[0], colour[1], colour[2]]);
  while (group.length < LEGACY.groupSize) group.push([0, 0, 0]);
  const channels = [0, 1, 2].map((channel) =>
    group.map((colour) => scaleChannel(colour[channel], brightness)),
  );
  const reports: Bytes[] = [];
  for (let channel = 0; channel < 3; channel++) {
    for (const bank of LEGACY.banks) {
      reports.push(legacyReport(bank, LEGACY.channelCmds[channel], channels[channel].slice(0, 7)));
      reports.push(
        legacyReport(bank, LEGACY.channelCmds[channel] + 3, channels[channel].slice(7, 13)),
      );
    }
  }
  return reports;
}

export function legacyFrameReports(leds: readonly RGB[], brightness = 255): Bytes[] {
  const reports: Bytes[] = [];
  for (let group = 0; group * LEGACY.groupSize < leds.length; group++) {
    reports.push(
      ...legacyGroupReports(
        leds.slice(group * LEGACY.groupSize, (group + 1) * LEGACY.groupSize),
        brightness,
      ),
    );
  }
  return reports;
}

// -------------------------------------------------------------------- v2
export function v2Checksum(buf: Uint8Array): number {
  let sum = 0;
  for (let i = 3; i < V2.packet; i++) sum += buf[i];
  return sum & 0xffff;
}

export function buildV2(
  cmd: number,
  length = 0,
  offset = 0,
  data: ArrayLike<number> = new Uint8Array(),
): Bytes {
  if (data.length > V2.chunk) throw new Error("data too long for one v2 packet");
  const buf = new Uint8Array(V2.packet);
  buf[0] = V2.reportId;
  buf[3] = cmd & 0xff;
  buf[4] = length & 0xff;
  buf[5] = offset & 0xff;
  buf[6] = (offset >> 8) & 0xff;
  buf.set(data, 8);
  const c = v2Checksum(buf);
  buf[1] = c & 0xff;
  buf[2] = c >> 8;
  return buf;
}

export function v2SlotFrame(
  leds: readonly RGB[],
  keys: readonly KeySlot[],
  brightness = 255,
): Bytes {
  const frame = new Uint8Array(V2.mapSize * 3);
  for (const key of keys) {
    const colour = leds[key.led] || [0, 0, 0];
    const slot = key.slot;
    if (slot === undefined || slot < 0 || slot >= V2.mapSize) continue;
    frame[slot * 3] = scaleChannel(colour[0], brightness);
    frame[slot * 3 + 1] = scaleChannel(colour[1], brightness);
    frame[slot * 3 + 2] = scaleChannel(colour[2], brightness);
  }
  return frame;
}

// ---------------------------------------------------------------- effects
export function effectLeds(
  effect: string,
  t: number,
  base: readonly RGB[],
  ledCount: number,
  keys: readonly PositionedKey[],
  speed = 1,
): RGB[] {
  if (effect === "off") return Array.from({ length: ledCount }, (): RGB => [0, 0, 0]);
  if (!isEffect(effect) || effect === "static") {
    return Array.from({ length: ledCount }, (_, index): RGB => base[index] || [0, 0, 0]);
  }
  const maxX = Math.max(1, ...keys.map((k) => k.x + k.w));
  const maxY = Math.max(1, ...keys.map((k) => k.y + k.h));
  const positions = new Map<number, [number, number]>(
    keys.map((k): [number, [number, number]] => [k.led, [k.x / maxX, k.y / maxY]]),
  );

  if (effect === "rainbow") {
    const phase = t * 60 * speed;
    return Array.from({ length: ledCount }, (_, index) =>
      hsvToRgb((index * 360) / Math.max(1, ledCount) + phase, 1, 1),
    );
  }
  if (effect === "wave") {
    const phase = t * 2 * speed;
    return Array.from({ length: ledCount }, (_, index) => {
      const [x, y] = positions.get(index) || [0, 0];
      const v = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin((x * 2 + y) * Math.PI * 2 - phase));
      return hsvToRgb((x * 240 + t * 30 * speed) % 360, 1, v);
    });
  }
  if (effect === "breathe") {
    const v = 0.15 + 0.85 * (0.5 + 0.5 * Math.sin(t * 2 * speed));
    return Array.from({ length: ledCount }, (_, index) => {
      const colour = base[index] || [0, 0, 0];
      return [clamp255(colour[0] * v), clamp255(colour[1] * v), clamp255(colour[2] * v)];
    });
  }
  if (effect === "scan") {
    const head = ((t * 0.45 * speed) % 1.2) - 0.1;
    return Array.from({ length: ledCount }, (_, index) => {
      const [x] = positions.get(index) || [0.5, 0.5];
      const dist = Math.abs(x - head);
      const v = Math.max(0, 1 - dist / 0.18);
      return hsvToRgb(200 + 60 * v, 1, v);
    });
  }
  return Array.from({ length: ledCount }, (_, index): RGB => base[index] || [0, 0, 0]);
}

const FIRMWARE_RATE = [2.0, 1.4, 1.0, 0.7, 0.45];

function rgbToF(colour: RGB): [number, number, number] {
  return [colour[0] / 255, colour[1] / 255, colour[2] / 255];
}

function hsv01(hue: number, saturation: number, value: number): [number, number, number] {
  return rgbToF(hsvToRgb(hue * 360, saturation, value));
}

function scale3(colour: [number, number, number], factor: number): [number, number, number] {
  return [colour[0] * factor, colour[1] * factor, colour[2] * factor];
}

function max3(a: [number, number, number], b: [number, number, number]): [number, number, number] {
  return [Math.max(a[0], b[0]), Math.max(a[1], b[1]), Math.max(a[2], b[2])];
}

function hueOf(colour: RGB): number {
  const r = colour[0] / 255;
  const g = colour[1] / 255;
  const b = colour[2] / 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const delta = max - min;
  if (delta <= Number.EPSILON) return 0;
  let hue: number;
  if (max === r) hue = 60 * (((g - b) / delta) % 6);
  else if (max === g) hue = 60 * ((b - r) / delta + 2);
  else hue = 60 * ((r - g) / delta + 4);
  return ((hue % 360) + 360) % 360;
}

const FW_TICK = 0.0006;

const SLOT_ORDER = [
  114, 96, 88, 80, 72, 64, 56, 48, 40, 32, 24, 16, 8, 0, 1, 2, 3, 4, 5, 13, 21, 29, 37, 45, 53, 61,
  69, 77, 85, 93, 109, 117, 125, 123, 115, 122, 121, 105, 119, 97, 89, 81, 73, 65, 57, 49, 41, 33,
  25, 17, 9, 10, 11, 12, 20, 28, 36, 44, 52, 60, 68, 76, 84, 92, 100, 108, 116, 106, 107, 98, 90,
  82, 74, 66, 58, 50, 42, 34, 26, 18, 19, 27, 35, 43, 51, 59, 67, 75, 83, 91, 99,
];

const MATRIX_SLOTS = [
  255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 0, 1, 2, 3, 4, 5, 8, 9, 10, 11, 12,
  13, 16, 17, 18, 19, 20, 21, 24, 25, 26, 27, 28, 255, 32, 33, 34, 35, 36, 255, 40, 41, 42, 43, 44,
  255, 48, 49, 50, 51, 52, 45, 56, 57, 58, 59, 60, 255, 64, 65, 66, 67, 68, 255, 72, 73, 74, 75, 76,
  77, 80, 81, 82, 83, 84, 85, 88, 89, 90, 91, 92, 93, 96, 97, 98, 99, 100, 255, 255, 105, 255, 255,
  108, 109, 114, 105, 106, 107, 255, 117, 255, 255, 255, 255, 116, 125, 255, 121, 122, 115, 123,
  255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255,
  255, 255, 255, 255, 255, 255,
];

const SERP_BRIGHT = [
  22, 24, 27, 30, 33, 36, 39, 42, 45, 49, 53, 57, 61, 65, 69, 73, 77, 81, 85, 89, 94, 99, 104, 109,
  114, 119, 124, 129, 134, 140, 146, 152, 158, 164, 170, 176, 182, 188, 194, 200, 206, 213, 220,
  227, 234, 241, 248, 255, 255, 248, 241, 234, 227, 220, 213, 206, 200, 194, 188, 182, 176, 170,
  164, 158, 152, 146, 140, 134, 129, 124, 119, 114, 109, 104, 99, 94, 89, 85, 81, 77, 73, 69, 65,
  61, 57, 53, 49, 45, 42, 39, 36, 33, 30, 27, 24, 22,
];

const CARTOON_GROUPS = [
  0, 255, 255, 255, 255, 255, 8, 125, 255, 255, 255, 255, 16, 117, 255, 255, 255, 255, 24, 109, 1,
  255, 255, 255, 32, 93, 9, 255, 255, 255, 40, 85, 17, 115, 255, 255, 48, 77, 25, 116, 2, 255, 56,
  255, 33, 255, 10, 255, 64, 255, 41, 108, 18, 99, 49, 92, 26, 122, 57, 84, 34, 106, 65, 76, 42, 91,
  73, 68, 50, 83, 81, 60, 58, 75, 74, 59, 67, 66, 57, 76, 65, 68, 73, 60, 81, 51, 82, 50, 75, 57,
  76, 65, 68, 81, 60, 73, 51, 82, 50, 75, 58, 67, 66, 59, 74, 58, 67, 66, 59, 82, 255, 255, 255,
  255, 255, 255, 255, 255, 255, 255,
];

const CARTOON_PAIRS = [
  57, 76, 65, 68, 73, 60, 81, 51, 82, 50, 75, 57, 76, 65, 68, 81, 60, 73, 51, 82, 50, 75, 58, 67,
  66, 59, 74, 58, 67, 66, 59, 82,
];

function fwPalette(index: number): [number, number, number] {
  return hsv01((((index % 192) + 192) % 192) / 192, 1, 1);
}

function fwPhaseDecay(phase: Uint8Array): void {
  for (let slot = 0; slot < 128; slot++) {
    const p = phase[slot];
    if (p === 0 || p === 255) continue;
    phase[slot] =
      p >= 0x80
        ? p - 6
        : p >= 0x40
          ? p - 5
          : p >= 0x20
            ? p - 4
            : p >= 0x10
              ? p - 3
              : p >= 0x08
                ? p - 2
                : p - 1;
  }
}

function fwScanBitmap(wave: Uint8Array[], phase: Uint8Array): void {
  for (let col = 0; col < 23; col++) {
    const bits = wave[0][col] | wave[1][col] | wave[2][col] | wave[3][col];
    for (let row = 0; row < 6; row++) {
      if ((bits & (1 << row)) !== 0) {
        const slot = MATRIX_SLOTS[col * 6 + row];
        if (slot < 128) phase[slot] = 0xfe;
      }
    }
  }
}

function fwWaveTransform(wave: Uint8Array[]): void {
  const [a, b, c, d] = wave.map((plane) => plane.slice());
  for (let i = 0; i < 23; i++) {
    const aNext = i + 1 < 23 ? a[i + 1] : 0;
    const dNext = i + 1 < 23 ? d[i + 1] : 0;
    const bPrev = i > 0 ? b[i - 1] : 0;
    const cPrev = i > 0 ? c[i - 1] : 0;
    wave[0][i] = ((a[i] >> 1) | aNext) & 0xff;
    wave[3][i] = ((d[i] << 1) | dNext) & 0xff;
    wave[1][i] = ((b[i] >> 1) | bPrev) & 0xff;
    wave[2][i] = ((c[i] << 1) | cPrev) & 0xff;
  }
}

function fwSeedBitmap(wave: Uint8Array[], slot: number): void {
  for (let cell = 0; cell < MATRIX_SLOTS.length; cell++) {
    if (MATRIX_SLOTS[cell] === slot) {
      const col = Math.floor(cell / 6);
      const row = cell % 6;
      const bit = 1 << row;
      for (const plane of wave) plane[col] |= bit;
    }
  }
}

function fwSpeedRing(key: PositionedKey, keys: readonly PositionedKey[]): number {
  const center = keys.find((candidate) => candidate.label === "U");
  if (!center) return 0;
  const ux = center.x + center.w / 2;
  const uy = center.y + center.h / 2;
  const dx = key.x + key.w / 2 - ux;
  const dy = key.y + key.h / 2 - uy;
  const distance = Math.hypot(dx, dy);
  const bounds = [14.5, 41.3, 71.3, 96.2, 119.8, 151.0, 185.5, 206.1, 239.7];
  return bounds.filter((bound) => distance > bound).length;
}

interface RainDrop {
  column: number;
  head: number;
  speed: number;
  hue: number;
}

/** Stateful approximation of the keyboard firmware effects (evision-rgb behaviour). */
export class FirmwareSim {
  private lastT = 0;
  private initialized = false;
  private mode = "";
  private pressed: Float32Array;
  private pressXY: Array<[number, number, number]> = [];
  private sparks: Float32Array;
  private sparkColours: RGB[];
  private drops: RainDrop[] = [];
  private rng = 0x9e3779b9;
  private phase = new Uint8Array(128);
  private hueTable = new Uint8Array(128);
  private wave = Array.from({ length: 4 }, () => new Uint8Array(23));
  private timerA = 0;
  private timerB = 0;
  private tickCarry = 0;
  private cartoonState = 0;
  private cartoonIndex = 0;
  private cartoonHue = 0;

  constructor(keyCount: number) {
    this.pressed = new Float32Array(keyCount).fill(-1e9);
    this.sparks = new Float32Array(keyCount);
    this.sparkColours = Array.from({ length: keyCount }, (): RGB => [255, 255, 255]);
  }

  private cartoonSpawn(slot: number, random: boolean): void {
    if (slot >= 128) return;
    this.phase[slot] = 0xfe;
    if (random) {
      this.cartoonHue = (this.cartoonHue + 0x0b) & 0xff;
      this.hueTable[slot] = this.cartoonHue;
    } else {
      this.hueTable[slot] = 0;
    }
  }

  private cartoonStep(random: boolean): void {
    switch (this.cartoonState) {
      case 0: {
        const base = this.cartoonIndex * 6;
        for (let offset = 0; offset < 6; offset++) {
          this.cartoonSpawn(CARTOON_GROUPS[base + offset], random);
        }
        this.cartoonIndex += 1;
        if (this.cartoonIndex >= 20) {
          this.cartoonIndex = 0;
          this.cartoonState = 1;
        }
        break;
      }
      case 1:
        if (this.cartoonIndex < 31) {
          const pair = this.cartoonIndex & 0x0f;
          this.cartoonSpawn(CARTOON_PAIRS[pair * 2], random);
          this.cartoonSpawn(CARTOON_PAIRS[pair * 2 + 1], random);
          this.cartoonIndex += 1;
        } else if (this.phase[0x42] === 0) {
          this.cartoonState = 2;
          this.cartoonIndex = 0;
        }
        break;
      case 2:
        fwSeedBitmap(this.wave, 0x42);
        this.cartoonState = 3;
        break;
      case 3:
        fwScanBitmap(this.wave, this.phase);
        fwWaveTransform(this.wave);
        if (this.phase[5] !== 0) this.cartoonState = 4;
        break;
      case 4:
        if (this.phase[5] === 0) {
          this.cartoonState = 0;
          this.cartoonIndex = 0;
        }
        break;
    }
  }

  private rand01(): number {
    let x = this.rng;
    x ^= x << 13;
    x ^= x >>> 17;
    x ^= x << 5;
    this.rng = x >>> 0;
    return this.rng / 4294967295;
  }

  press(led: number, t: number, keys: readonly PositionedKey[]): void {
    const index = keys.findIndex((key) => key.led === led);
    if (index < 0) return;
    const maxX = Math.max(1, ...keys.map((key) => key.x + key.w));
    const maxY = Math.max(1, ...keys.map((key) => key.y + key.h));
    const key = keys[index];
    const x = (key.x + key.w / 2) / maxX;
    const yy = ((key.y + key.h / 2) / maxY) * 0.35;
    this.pressed[index] = t;
    this.pressXY.push([t, x, yy]);
    if (this.pressXY.length > 128) this.pressXY.splice(0, this.pressXY.length - 128);
  }

  render(
    mode: string,
    t: number,
    keys: readonly PositionedKey[],
    ledCount: number,
    colour: RGB,
    brightness: number,
    speed: number,
    direction: number,
    variant: number,
    random: boolean,
    base: readonly RGB[],
  ): RGB[] {
    if (mode !== this.mode) {
      this.mode = mode;
      this.pressed.fill(-1e9);
      this.pressXY = [];
      this.drops = [];
      this.sparks.fill(0);
      this.sparkColours = Array.from({ length: keys.length }, (): RGB => [255, 255, 255]);
      this.phase.fill(0);
      this.hueTable.fill(0);
      this.wave = Array.from({ length: 4 }, () => new Uint8Array(23));
      this.timerA = 0;
      this.timerB = 0;
      this.tickCarry = 0;
      this.cartoonState = 0;
      this.cartoonIndex = 0;
      this.cartoonHue = 0;
      if (mode === "wave") {
        for (const plane of this.wave) plane[9] = 0x40;
        for (let slot = 0; slot < 128; slot++) {
          this.hueTable[slot] = (slot * 53 + 17) % 192;
        }
      }
      this.lastT = t;
    }
    if (!this.initialized) {
      this.initialized = true;
      this.lastT = t;
    }
    const dt = Math.max(0, t - this.lastT);
    this.lastT = t;
    const sp = Math.max(0, Math.min(4, Math.round(speed)));
    const rate = FIRMWARE_RATE[sp];
    const level = 0.2 + (0.8 * Math.max(0, Math.min(4, Math.round(brightness)))) / 4;
    const colourF = rgbToF(colour);
    const hue0 = hueOf(colour) / 360;
    const colourAt = (useRandom: boolean, k: number): [number, number, number] =>
      useRandom ? hsv01(hue0 + 0.37 * Math.floor(k), 1, 1) : colourF;
    const maxX = Math.max(1, ...keys.map((key) => key.x + key.w));
    const maxY = Math.max(1, ...keys.map((key) => key.y + key.h));
    const positions = keys.map((key): [number, number, number] => {
      const x = (key.x + key.w / 2) / maxX;
      const y = (key.y + key.h / 2) / maxY;
      return [x, y, y * 0.35];
    });

    if (mode === "rain") {
      const chance = dt * 2.5 * rate;
      if (positions.length && this.rand01() < chance) {
        const pick = Math.min(positions.length - 1, Math.floor(this.rand01() * positions.length));
        this.drops.push({
          column: positions[pick][0],
          head: -0.05,
          speed: 0.9 + 0.4 * this.rand01(),
          hue: this.rand01(),
        });
      }
      for (const drop of this.drops) drop.head += dt * drop.speed * rate;
      this.drops = this.drops.filter((drop) => drop.head < 1.4);
    }
    if (mode === "stars") {
      const decay = Math.exp(-dt * 2.5 * rate);
      for (let index = 0; index < this.sparks.length; index++) this.sparks[index] *= decay;
      const chance = dt * 0.25 * rate;
      for (let index = 0; index < keys.length; index++) {
        if (this.rand01() < chance) {
          this.sparks[index] = 1;
          this.sparkColours[index] = random ? hsv01(this.rand01(), 1, 1) : colourF;
        }
      }
    }

    if (mode === "wave" || mode === "cartoon") {
      this.tickCarry += dt;
      let ticks = Math.floor(this.tickCarry / FW_TICK);
      if (ticks > 10000) {
        ticks = 10000;
        this.tickCarry = 0;
      } else {
        this.tickCarry -= ticks * FW_TICK;
      }
      for (let tick = 0; tick < ticks; tick++) {
        if (mode === "wave") {
          const bits = this.wave[0][9] | this.wave[1][9] | this.wave[2][9] | this.wave[3][9];
          if (bits === 0x01 || bits === 0x40) {
            for (const plane of this.wave) plane[9] |= bits;
          }
          this.timerA += 1;
          this.timerB += 1;
          if (this.timerA >= 25 * sp + 50) {
            this.timerA = 0;
            fwScanBitmap(this.wave, this.phase);
            fwWaveTransform(this.wave);
          }
          if (this.timerB >= 2 * (sp + 2)) {
            this.timerB = 0;
            fwPhaseDecay(this.phase);
          }
        } else {
          this.timerB += 1;
          this.timerA += 1;
          if (this.timerB >= 2 * (sp + 2)) {
            this.timerB = 0;
            fwPhaseDecay(this.phase);
          }
          if (this.timerA >= 20 * (sp + 1)) {
            this.timerA = 0;
            this.cartoonStep(random);
          }
        }
      }
    }

    const keyOrders = keys.map((key) =>
      SLOT_ORDER.indexOf((key as PositionedKey & { slot?: number }).slot ?? 0),
    );
    const speedRings = mode === "speed" ? keys.map((key) => fwSpeedRing(key, keys)) : [];
    const spectrumInterval = FW_TICK * (40 * sp + 60);
    const spectrumSteps = Math.floor(Math.max(0, t) / spectrumInterval);
    const spectrumPhase = direction === 0 ? -spectrumSteps : spectrumSteps;
    const serpentineInterval = FW_TICK * (5 * sp + 5);
    const serpentineSteps = Math.floor(Math.max(0, t) / serpentineInterval);
    const serpentineBase = direction === 0 ? -serpentineSteps : serpentineSteps;
    const speedInterval = FW_TICK * 20;
    const speedSteps = Math.floor(Math.max(0, t) / speedInterval);
    const speedBase = direction === 0 ? -speedSteps : speedSteps;
    const flowerInterval = FW_TICK * (5 * sp + 25);
    const flowerSteps = Math.floor(Math.max(0, t) / flowerInterval);

    const out: RGB[] = Array.from({ length: ledCount }, (): RGB => [0, 0, 0]);
    const tau = Math.PI * 2;
    for (let index = 0; index < keys.length; index++) {
      const key = keys[index];
      const [cx, cy, yy] = positions[index];
      const x = direction === 1 ? 1 - cx : cx;
      const slot = (key as PositionedKey & { slot?: number }).slot ?? 0;
      let result: [number, number, number] = [0, 0, 0];
      switch (mode) {
        case "custom":
          result = rgbToF(base[key.led] || [0, 0, 0]);
          break;
        case "normal":
          result = colourAt(random, (t * rate) / 4);
          break;
        case "breath": {
          const period = 4 / rate;
          const value = 0.5 - 0.5 * Math.cos((tau * t) / period);
          result = scale3(colourAt(random, t / period), value);
          break;
        }
        case "corrugated":
          result = hsv01(x * 0.9 - t * 0.35 * rate, 1, 1);
          break;
        case "wave": {
          const p = this.phase[slot] ?? 0;
          if (p !== 0) {
            const base = random ? hsv01((this.hueTable[slot] ?? 0) / 192, 1, 1) : colourF;
            result = scale3(base, p / 255);
          }
          break;
        }
        case "spectrum":
          result = fwPalette(spectrumPhase);
          break;
        case "roll": {
          const rollY = direction === 1 ? 1 - cy : cy;
          result = hsv01(rollY * 0.8 - t * 0.3 * rate, 1, 1);
          break;
        }
        case "speed": {
          const ring = speedRings[index] ?? 0;
          result = fwPalette(speedBase + 16 * (ring + 1));
          break;
        }
        case "serpentine": {
          const order = Math.max(0, keyOrders[index]);
          if (random) {
            const phase = (((serpentineBase + 5 * order) % 192) + 192) % 192;
            result = fwPalette(phase);
          } else {
            const phase = (((serpentineBase + 5 * order) % 96) + 96) % 96;
            result = scale3(colourF, SERP_BRIGHT[phase] / 255);
          }
          break;
        }
        case "flowers": {
          const order = Math.max(0, keyOrders[index]);
          const hue = (((33 * (order + 1) + flowerSteps) % 192) + 192) % 192;
          result = fwPalette(hue);
          break;
        }
        case "cloud": {
          const n =
            (Math.sin(x * 6 + t * 0.7 * rate) +
              Math.sin(yy * 14 - t * 0.5 * rate) +
              Math.sin((x + yy) * 4 + t * 0.3 * rate)) /
            3;
          result = hsv01(0.5 + n * 0.5 + t * 0.05 * rate, 1, 0.6 + 0.4 * Math.abs(n));
          break;
        }
        case "traverse": {
          for (const [t0, px, py] of this.pressXY) {
            const age = t - t0;
            if (age >= 2 || Math.abs(yy - py) >= 0.02) continue;
            const dx = Math.abs(cx - px);
            const front = age * 0.9 * rate;
            const trail = dx <= front ? Math.exp(-(front - dx) / 0.15) : 0;
            const value = trail * Math.max(0, 1 - age / 2);
            const col = random ? hsv01(cx * 0.8 + age, 1, 1) : colourF;
            result = max3(result, scale3(col, value));
          }
          break;
        }
        case "scan": {
          const raw = (t * 0.5 * rate) % 2;
          const pos = raw <= 1 ? raw : 2 - raw;
          const band = Math.exp(-Math.pow((x - pos) / 0.07, 2));
          const col = random ? hsv01(t * 0.1, 1, 1) : colourF;
          result = scale3(col, band);
          break;
        }
        case "cartoon": {
          const p = this.phase[slot] ?? 0;
          if (p !== 0) {
            const base = random ? hsv01(((this.hueTable[slot] ?? 0) % 192) / 192, 1, 1) : colourF;
            result = scale3(base, p / 255);
          }
          break;
        }
        case "rain": {
          for (const drop of this.drops) {
            if (Math.abs(cx - drop.column) >= 0.04) continue;
            const above = drop.head - cy;
            if (above < -0.05 || above >= 0.35) continue;
            const value = Math.exp(-Math.max(above, 0) / 0.12);
            const col = random ? hsv01(drop.hue, 1, 1) : colourF;
            result = max3(result, scale3(col, value));
          }
          break;
        }
        case "stars": {
          const spark = this.sparks[index] ?? 0;
          const col = this.sparkColours[index] ?? colourF;
          result = scale3(col, spark);
          break;
        }
        case "surmount": {
          const v = Math.max(0, Math.min(3, Math.round(variant)));
          if (v === 0) result = [1, 0.6, 0.75];
          else if (v === 1)
            result = [(colourF[0] + 1) / 2, (colourF[1] + 1) / 2, (colourF[2] + 1) / 2];
          else if (v === 2) result = scale3(colourF, 0.55);
          else result = colourF;
          break;
        }
        case "reaction":
        case "ripples": {
          const pressed = this.pressed[index] ?? -1e9;
          const flash = Math.exp(-Math.max(t - pressed, 0) * 2.5 * rate);
          let frame = scale3(colourAt(random, t), flash);
          if (mode === "ripples") {
            for (const [t0, px, py] of this.pressXY) {
              const age = t - t0;
              if (age >= 1.5) continue;
              const d = Math.hypot(cx - px, yy - py);
              const ring =
                Math.exp(-Math.pow((d - age * 0.9 * rate) / 0.06, 2)) * Math.max(0, 1 - age / 1.5);
              frame = max3(frame, scale3(colourAt(random, t), ring));
            }
          }
          result = frame;
          break;
        }
        default:
          result = colourF;
      }
      if (key.led >= 0 && key.led < out.length) {
        out[key.led] = [
          clamp255(Math.max(0, Math.min(1, result[0] * level)) * 255),
          clamp255(Math.max(0, Math.min(1, result[1] * level)) * 255),
          clamp255(Math.max(0, Math.min(1, result[2] * level)) * 255),
        ];
      }
    }
    return out;
  }
}
