import { describe, expect, test } from "bun:test";
import layout from "../layout.json";
import {
  EFFECTS,
  LEGACY,
  MODES,
  V2,
  buildV2,
  clamp255,
  directionLabelsForMode,
  effectLeds,
  firmwareEffectLeds,
  hsvToRgb,
  supportsVariant,
  legacyFrameReports,
  parseHex,
  scaleChannel,
  toHex,
  v2Checksum,
  v2SlotFrame,
} from "../protocol";
import type { RGB } from "../protocol";

const hex = (bytes: Uint8Array | readonly number[]): string =>
  Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");

describe("layout", () => {
  test("describes the AK820 board", () => {
    expect(layout.keys.length).toBe(82);
    expect(layout.led_count).toBe(116);
    expect(layout.group_size).toBe(13);
    expect(layout.group_count).toBe(9);
    expect(layout.canvas).toEqual({
      width: 474,
      height: 185,
      origin_x: 100,
      origin_y: 17,
    });
  });

  test("matches the protocol identifiers", () => {
    expect(layout.vid).toBe(LEGACY.vid);
    expect(layout.pid).toBe(LEGACY.pid);
    expect(layout.v2.vid).toBe(V2.vid);
    expect(layout.v2.pid).toBe(V2.pid);
    expect(layout.v2.usage_page).toBe(V2.usagePage);
    expect(layout.v2.usage).toBe(V2.usage);
    expect(layout.v2.report_id).toBe(V2.reportId);
    expect(layout.v2.packet_size).toBe(V2.packet);
    expect(layout.v2.map_size).toBe(V2.mapSize);
  });

  test("has unique LED and slot assignments", () => {
    const leds = layout.keys.map((key) => key.led);
    const slots = layout.keys.map((key) => key.slot);
    expect(new Set(leds).size).toBe(leds.length);
    expect(new Set(slots).size).toBe(slots.length);
    for (const slot of slots) {
      expect(slot).toBeGreaterThanOrEqual(0);
      expect(slot).toBeLessThan(V2.mapSize);
    }
  });
});

describe("colour helpers", () => {
  test("parseHex accepts short and long forms", () => {
    expect(parseHex("#abc")).toEqual([170, 187, 204]);
    expect(parseHex("ff8000")).toEqual([255, 128, 0]);
    expect(() => parseHex("nope")).toThrow("expected RRGGBB");
  });

  test("toHex clamps channels", () => {
    expect(toHex([170, 187, 204])).toBe("#aabbcc");
    expect(toHex([300, -5, 12.6])).toBe("#ff000d");
  });

  test("clamp255 rounds and bounds", () => {
    expect(clamp255(12.6)).toBe(13);
    expect(clamp255(-1)).toBe(0);
    expect(clamp255(300)).toBe(255);
  });

  test("hsvToRgb returns primary colours", () => {
    expect(hsvToRgb(0, 1, 1)).toEqual([255, 0, 0]);
    expect(hsvToRgb(120, 1, 1)).toEqual([0, 255, 0]);
    expect(hsvToRgb(240, 1, 1)).toEqual([0, 0, 255]);
    expect(hsvToRgb(360, 1, 1)).toEqual([255, 0, 0]);
  });

  test("scaleChannel matches the official clamp", () => {
    expect(scaleChannel(255, 255)).toBe(247);
    expect(scaleChannel(255, 128)).toBe(127);
    expect(scaleChannel(300, -5)).toBe(0);
  });
});

describe("EVision V2 packets", () => {
  test("buildV2 produces the known read-caps packet", () => {
    const packet = buildV2(V2.cmd.readCaps, 0x22);
    expect(packet.length).toBe(V2.packet);
    expect(hex(packet)).toBe(`0425000322${"00".repeat(59)}`);
    expect(v2Checksum(packet)).toBe(0x25);
  });

  test("buildV2 rejects oversized payloads", () => {
    expect(() => buildV2(0x01, 0, 0, new Uint8Array(V2.chunk + 1))).toThrow("data too long");
  });

  test("v2SlotFrame writes colours into the 128-slot map", () => {
    const keys = [
      { led: 0, slot: 0 },
      { led: 1, slot: 127 },
      { led: 2, slot: 128 },
      { led: 3, slot: -1 },
    ];
    const leds: RGB[] = [
      [255, 0, 0],
      [0, 255, 0],
      [0, 0, 255],
      [255, 255, 255],
    ];
    const frame = v2SlotFrame(leds, keys, 255);
    expect(frame.length).toBe(V2.mapSize * 3);
    expect(frame.slice(0, 3)).toEqual(new Uint8Array([247, 0, 0]));
    expect(frame.slice(381, 384)).toEqual(new Uint8Array([0, 247, 0]));
  });
});

describe("legacy reports", () => {
  test("a full white frame is 108 reports", () => {
    const leds: RGB[] = Array.from({ length: layout.led_count }, (): RGB => [255, 255, 255]);
    const reports = legacyFrameReports(leds, 255);
    expect(reports.length).toBe(108);
    expect(reports.every((report) => report.length === LEGACY.reportLen)).toBe(true);
    expect(reports.every((report) => report[0] === LEGACY.reportId)).toBe(true);
    expect(hex(reports[0])).toBe(`ff22aa00${"f7".repeat(7)}${"00".repeat(6)}`);
    expect(hex(reports[1])).toBe(`ff22ad00${"f7".repeat(6)}${"00".repeat(7)}`);
  });
});

describe("software effects", () => {
  const base: RGB[] = [
    [10, 20, 30],
    [40, 50, 60],
  ];

  test("static and unknown effects return the painted colours", () => {
    expect(effectLeds("static", 0, base, 2, [])).toEqual(base);
    expect(effectLeds("not-an-effect", 0, base, 2, [])).toEqual(base);
  });

  test("off returns black", () => {
    expect(effectLeds("off", 0, base, 2, [])).toEqual([
      [0, 0, 0],
      [0, 0, 0],
    ]);
  });

  test("rainbow returns one in-range colour per LED", () => {
    const leds = effectLeds("rainbow", 0, base, 12, []);
    expect(leds.length).toBe(12);
    expect(
      leds.every(
        (colour) =>
          colour.length === 3 && colour.every((channel) => channel >= 0 && channel <= 255),
      ),
    ).toBe(true);
    expect(EFFECTS).toContain("rainbow");
    expect(EFFECTS).toContain("screen");
  });
});

describe("firmware effect simulation", () => {
  const keys = layout.keys;
  const base: RGB[] = Array.from({ length: layout.led_count }, (): RGB => [255, 255, 255]);

  test("direction and variant capabilities match the protocol", () => {
    expect(directionLabelsForMode("serpentine")).toEqual(["Clockwise", "Anticlockwise"]);
    expect(directionLabelsForMode("roll")).toEqual(["Down to up", "Up to down"]);
    expect(directionLabelsForMode("speed")).toEqual(["Outside in", "Inside out"]);
    expect(directionLabelsForMode("normal")).toBeNull();
    expect(supportsVariant("surmount")).toBe(true);
    expect(supportsVariant("normal")).toBe(false);
  });

  test("normal and custom modes match the base colours", () => {
    const normal = firmwareEffectLeds(
      "normal",
      1.2,
      keys,
      layout.led_count,
      [255, 80, 20],
      4,
      2,
      0,
      0,
      false,
      base,
    );
    for (const key of keys) expect(normal[key.led]).toEqual([255, 80, 20]);
    const custom = firmwareEffectLeds(
      "custom",
      1.2,
      keys,
      layout.led_count,
      [255, 80, 20],
      4,
      2,
      0,
      0,
      false,
      base,
    );
    for (const key of keys) expect(custom[key.led]).toEqual([255, 255, 255]);
    const dim = firmwareEffectLeds(
      "normal",
      0,
      keys,
      layout.led_count,
      [255, 80, 20],
      0,
      2,
      0,
      0,
      false,
      base,
    );
    expect(dim.every((pixel) => pixel.every((channel) => channel === 0))).toBe(true);
  });

  test("every firmware mode produces a non-empty frame", () => {
    for (const mode of Object.keys(MODES)) {
      const frame = firmwareEffectLeds(
        mode,
        1.2,
        keys,
        layout.led_count,
        [255, 80, 20],
        4,
        2,
        0,
        0,
        false,
        base,
      );
      expect(frame.length).toBe(layout.led_count);
      expect(frame.some((pixel) => pixel.some((channel) => channel > 0))).toBe(true);
    }
  });
});
