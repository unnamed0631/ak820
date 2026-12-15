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
  0x0c: ["Down to up", "Up to down"],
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

function scaleRgb(colour: RGB, factor: number): RGB {
  return [clamp255(colour[0] * factor), clamp255(colour[1] * factor), clamp255(colour[2] * factor)];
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

function hash01(seed: number): number {
  let x = (seed + 0x9e3779b9) >>> 0;
  x ^= x >>> 16;
  x = Math.imul(x, 0x7feb352d) >>> 0;
  x ^= x >>> 15;
  x = Math.imul(x, 0x846ca68b) >>> 0;
  x ^= x >>> 16;
  return (x & 0xffffff) / 16777215;
}

function firmwareHue(led: number, formula: number, random: boolean): number {
  if (random) return hash01(led * 37 + 11) * 360;
  return ((formula % 360) + 360) % 360;
}

/** Approximate the keyboard's stored light effects for the on-screen preview. */
export function firmwareEffectLeds(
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
  const brightnessFactor = Math.max(0, Math.min(4, Math.round(brightness))) / 4;
  if (brightnessFactor <= 0) return Array.from({ length: ledCount }, (): RGB => [0, 0, 0]);
  const speedFactors = [0.35, 0.65, 1, 1.5, 2.2];
  const speedFactor = speedFactors[Math.max(0, Math.min(4, Math.round(speed)))];
  const time = t * speedFactor;
  const maxX = Math.max(1, ...keys.map((key) => key.x + key.w));
  const maxY = Math.max(1, ...keys.map((key) => key.y + key.h));
  const baseHue = hueOf(colour);
  const out: RGB[] = Array.from({ length: ledCount }, (): RGB => [0, 0, 0]);
  const tau = Math.PI * 2;
  for (const key of keys) {
    const cx = (key.x + key.w / 2) / maxX;
    const cy = (key.y + key.h / 2) / maxY;
    const x = direction === 0 ? cx : 1 - cx;
    const y = cy;
    const led = key.led;
    const keyColour: RGB = random ? hsvToRgb(hash01(led * 37 + 11) * 360, 0.9, 1) : colour;
    let result: RGB;
    switch (mode) {
      case "normal":
        result = keyColour;
        break;
      case "custom":
        result = base[led] ? ([...base[led]] as RGB) : [0, 0, 0];
        break;
      case "breath": {
        const pulse = 0.2 + 0.8 * (0.5 + 0.5 * Math.sin(time * 2));
        result = scaleRgb(keyColour, pulse);
        break;
      }
      case "spectrum":
        result = hsvToRgb((x * 180 + y * 90 + time * 42) % 360, 0.9, 0.95);
        break;
      case "wave": {
        const value = 0.3 + 0.7 * (0.5 + 0.5 * Math.sin((x * 2 + y) * tau - time * 2));
        result = hsvToRgb(
          firmwareHue(led, x * 240 + time * 36 + baseHue * 0.2, random),
          0.95,
          value,
        );
        break;
      }
      case "roll": {
        const value = 0.2 + 0.8 * (0.5 + 0.5 * Math.sin(x * tau * 2 - time * 3));
        result = scaleRgb(keyColour, value);
        break;
      }
      case "corrugated": {
        const value = 0.22 + 0.78 * (0.5 + 0.5 * Math.sin((x * 4 + y * 2) * tau - time * 2.4));
        result = scaleRgb(keyColour, value);
        break;
      }
      case "cloud": {
        const cloud = 0.5 + 0.25 * (Math.sin(x * 5 + time * 0.7) + Math.sin(y * 4 - time * 0.5));
        const value = 0.25 + 0.75 * Math.max(0, Math.min(1, cloud));
        result = hsvToRgb(
          firmwareHue(led, baseHue + x * 50 + y * 30 + time * 12, random),
          0.55,
          value,
        );
        break;
      }
      case "serpentine": {
        const head = ((((time * 0.45) % 1.4) + 1.4) % 1.4) - 0.2;
        const distance = Math.abs(x + y * 0.25 - head);
        const value = distance < 0.16 ? 1 - (distance / 0.16) * 0.65 : 0.08;
        result = hsvToRgb(firmwareHue(led, baseHue + head * 180 + y * 40, random), 0.95, value);
        break;
      }
      case "reaction": {
        const period = 1.2;
        const phase = (time * 0.8 + hash01(led * 53 + 7) * period) % period;
        const value = phase < 0.22 ? 1 - (phase / 0.22) * 0.75 : 0.07;
        result = hsvToRgb(firmwareHue(led, baseHue + 20 + y * 60, random), 0.85, value);
        break;
      }
      case "ripples": {
        const distance = Math.hypot(x - 0.5, y - 0.5);
        const value = 0.2 + 0.8 * (0.5 + 0.5 * Math.sin(distance * 18 - time * 4));
        result = hsvToRgb(
          firmwareHue(led, baseHue + distance * 180 + time * 15, random),
          0.85,
          value,
        );
        break;
      }
      case "traverse": {
        const head = ((((time * 0.35) % 1.3) + 1.3) % 1.3) - 0.15;
        const distance = Math.abs(x - head);
        const value = distance < 0.12 ? 1 - (distance / 0.12) * 0.55 : 0.07;
        result = scaleRgb(keyColour, value);
        break;
      }
      case "stars": {
        const phase = (time * 0.55 + hash01(led * 71 + 3)) % 1;
        const value = phase > 0.82 ? (phase - 0.82) / 0.18 : 0.04;
        result = hsvToRgb(firmwareHue(led, baseHue + 20, random), 0.55, value);
        break;
      }
      case "flowers": {
        const angle = Math.atan2(y - 0.5, x - 0.5);
        const distance = Math.hypot(x - 0.5, y - 0.5);
        const bloom = 0.5 + 0.5 * Math.sin(angle * 6 + time * 1.5);
        const wave = 0.5 + 0.5 * Math.sin(distance * 12 - time * 2);
        const value = Math.max(0, Math.min(1, 0.2 + 0.8 * wave * (0.55 + 0.45 * bloom)));
        result = hsvToRgb(
          firmwareHue(led, baseHue + (angle * 180) / Math.PI + time * 18, random),
          0.85,
          value,
        );
        break;
      }
      case "cartoon": {
        const cell = Math.floor(x * 4) + Math.floor(y * 3);
        const flow = Math.floor(time * 0.8);
        const hue = ((((cell + flow) * 60) % 360) + 360) % 360;
        result = hsvToRgb(firmwareHue(led, hue, random), 0.85, 1);
        break;
      }
      case "rain": {
        const column = Math.floor(x * 8);
        const columnHash = hash01(column * 29 + 5);
        const phase = (time * (0.55 + columnHash * 0.75) + columnHash * 7) % 1;
        const distance = Math.abs(y - phase);
        const value = Math.max(0, 1 - distance / 0.16) * (0.45 + 0.55 * columnHash);
        result = hsvToRgb(firmwareHue(led, 190 + 50 * columnHash, random), 0.75, value);
        break;
      }
      case "scan": {
        const head = ((((time * 0.5) % 1.2) + 1.2) % 1.2) - 0.1;
        const distance = Math.abs(x - head);
        const value = Math.max(0, 1 - distance / 0.18);
        result = hsvToRgb(firmwareHue(led, 200 + 60 * value, random), 0.9, value);
        break;
      }
      case "surmount": {
        let value: number;
        switch (Math.max(0, Math.min(3, Math.round(variant)))) {
          case 0:
            value = 0.25 + 0.75 * (0.5 + 0.5 * Math.sin(x * tau * 4 - time * 2.5));
            break;
          case 1:
            value = Math.floor(x * 6 + time * 0.4) % 2 === 0 ? 1 : 0.16;
            break;
          case 2: {
            const cell = Math.floor(x * 4) + Math.floor(y * 4) + Math.floor(time * 1.5);
            value = cell % 2 === 0 ? 1 : 0.22;
            break;
          }
          default:
            value = 0.25 + 0.75 * (0.5 + 0.5 * Math.sin((x + y) * 3 * tau - time * 3));
        }
        result = hsvToRgb(firmwareHue(led, baseHue + x * 120 + y * 60, random), 0.85, value);
        break;
      }
      case "speed": {
        const head = ((((time * 0.6) % 1.3) + 1.3) % 1.3) - 0.15;
        const distance = Math.abs(x * 0.75 + y * 0.25 - head);
        const value = Math.max(0, 1 - distance / 0.14);
        result = scaleRgb(keyColour, 0.12 + 0.88 * value);
        break;
      }
      default:
        result = keyColour;
    }
    result = scaleRgb(result, brightnessFactor);
    if (led >= 0 && led < out.length) out[led] = result;
  }
  return out;
}
