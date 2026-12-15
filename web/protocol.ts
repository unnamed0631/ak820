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

export const EFFECTS = ["static", "rainbow", "wave", "breathe", "scan", "screen", "off"] as const;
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

  constructor(keyCount: number) {
    this.pressed = new Float32Array(keyCount).fill(-1e9);
    this.sparks = new Float32Array(keyCount);
    this.sparkColours = Array.from({ length: keyCount }, (): RGB => [255, 255, 255]);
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
      this.lastT = t;
    }
    if (!this.initialized) {
      this.initialized = true;
      this.lastT = t;
    }
    const dt = Math.max(0, t - this.lastT);
    this.lastT = t;
    const rate = FIRMWARE_RATE[Math.max(0, Math.min(4, Math.round(speed)))];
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
    if (mode === "stars" || mode === "flowers") {
      const decay = Math.exp(-dt * 2.5 * rate);
      for (let index = 0; index < this.sparks.length; index++) this.sparks[index] *= decay;
      const chance = dt * (mode === "stars" ? 0.25 : 0.6) * rate;
      const randomColours = random || mode === "flowers";
      for (let index = 0; index < keys.length; index++) {
        if (this.rand01() < chance) {
          this.sparks[index] = 1;
          this.sparkColours[index] = randomColours ? hsv01(this.rand01(), 1, 1) : colourF;
        }
      }
    }

    const out: RGB[] = Array.from({ length: ledCount }, (): RGB => [0, 0, 0]);
    const tau = Math.PI * 2;
    for (let index = 0; index < keys.length; index++) {
      const key = keys[index];
      const [cx, cy, yy] = positions[index];
      const x = direction === 1 ? 1 - cx : cx;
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
        case "wave":
          result = hsv01(x * 0.6 + yy * 0.8 - t * 0.3 * rate, 1, 1);
          break;
        case "spectrum":
          result = hsv01((x + yy) * 0.7 - t * 0.25 * rate, 1, 1);
          break;
        case "roll": {
          const rollY = direction === 1 ? 1 - cy : cy;
          result = hsv01(rollY * 0.8 - t * 0.3 * rate, 1, 1);
          break;
        }
        case "speed": {
          const period = 0.7 / rate;
          const velocity = 1.2 * rate;
          const current = Math.floor(t / period);
          let best: [number, number, number] = [0, 0, 0];
          for (let k = current - 2; k <= current; k++) {
            if (k < 0) continue;
            const pos = (t - k * period) * velocity;
            const band = Math.exp(-Math.pow((x - pos) / 0.06, 2));
            const pulse = hsv01(hue0 + 0.17 * k, 1, 1);
            best = max3(best, scale3(pulse, band));
          }
          result = best;
          break;
        }
        case "serpentine": {
          const row = Math.round(cy * 5);
          const baseX = ((row % 2) + 2) % 2 === 0 ? x : 1 - x;
          const path = baseX / 6 + row / 6;
          result = hsv01(path * 1.5 - t * 0.3 * rate, 1, 1);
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
          const period = 3 / rate;
          const cycle = Math.floor(t / period);
          const p = t / period - cycle;
          const radius = 0.06 + 0.3 * Math.min(1, p / 0.6);
          const fade = p < 0.6 ? 1 : Math.max(0, 1 - (p - 0.6) / 0.35);
          const jIndex = keys.findIndex(
            (candidate) => (candidate as PositionedKey & { label?: string }).label === "J",
          );
          const useIndex = jIndex >= 0 ? jIndex : Math.floor(keys.length / 2);
          const jPos = positions[useIndex] || [0.55, 0.16, 0.16];
          const d = Math.hypot(cx - jPos[0], yy - jPos[2]);
          const value = Math.max(0, Math.min(1, 1 - d / radius)) * fade;
          result = scale3(hsv01(hue0 + 0.23 * cycle + d, 1, 1), value);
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
        case "stars":
        case "flowers": {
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
