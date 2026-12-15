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
  FirmwareSim,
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
    expect(EFFECTS).not.toContain("screen");
  });
});

describe("firmware effect simulation", () => {
  const keys = layout.keys;
  const base: RGB[] = Array.from({ length: layout.led_count }, (): RGB => [255, 255, 255]);

  const render = (
    sim: FirmwareSim,
    mode: string,
    t: number,
    colour: RGB = [255, 80, 20],
    brightness = 4,
    random = false,
  ): RGB[] =>
    sim.render(mode, t, keys, layout.led_count, colour, brightness, 2, 0, 0, random, base);

  test("direction and variant capabilities match the protocol", () => {
    expect(directionLabelsForMode("serpentine")).toEqual(["Clockwise", "Anticlockwise"]);
    expect(directionLabelsForMode("roll")).toEqual(["Top to bottom", "Bottom to top"]);
    expect(directionLabelsForMode("speed")).toEqual(["Outside in", "Inside out"]);
    expect(directionLabelsForMode("normal")).toBeNull();
    expect(supportsVariant("surmount")).toBe(true);
    expect(supportsVariant("normal")).toBe(false);
  });

  test("normal and custom modes match the base colours", () => {
    const sim = new FirmwareSim(keys.length);
    const normal = render(sim, "normal", 1.2);
    for (const key of keys) expect(normal[key.led]).toEqual([255, 80, 20]);
    const custom = render(sim, "custom", 1.2);
    for (const key of keys) expect(custom[key.led]).toEqual([255, 255, 255]);
    const dim = render(sim, "normal", 1.2, [255, 80, 20], 0);
    expect(dim.some((pixel) => pixel.some((channel) => channel > 0))).toBe(true);
    expect(dim.every((pixel) => pixel[0] < 255)).toBe(true);
  });

  test("reactive modes wait for a key press", () => {
    for (const mode of ["reaction", "ripples", "traverse"]) {
      const sim = new FirmwareSim(keys.length);
      const idle = render(sim, mode, 1);
      expect(idle.every((pixel) => pixel.every((channel) => channel === 0))).toBe(true);
      sim.press(keys[40].led, 1, keys);
      const lit = render(sim, mode, 1.05);
      expect(lit.some((pixel) => pixel.some((channel) => channel > 0))).toBe(true);
    }
  });

  test("every firmware mode produces a visible frame", () => {
    for (const mode of Object.keys(MODES)) {
      const sim = new FirmwareSim(keys.length);
      let lit = false;
      for (let step = 0; step < 90; step++) {
        const t = step / 30;
        if (["reaction", "ripples", "traverse"].includes(mode) && step === 30) {
          sim.press(keys[40].led, t, keys);
        }
        const frame = render(sim, mode, t);
        expect(frame.length).toBe(layout.led_count);
        lit ||= frame.some((pixel) => pixel.some((channel) => channel > 0));
      }
      expect(lit, mode).toBe(true);
    }
  });

  test("roll is a vertical rainbow", () => {
    const sim = new FirmwareSim(keys.length);
    const frame = render(sim, "roll", 0.5, [255, 255, 255]);
    const f1 = keys.find((key) => key.label === "F1")!;
    const f2 = keys.find((key) => key.label === "F2")!;
    const ctrl = keys.find((key) => key.label === "Ctrl")!;
    expect(frame[f1.led]).toEqual(frame[f2.led]);
    expect(frame[f1.led]).not.toEqual(frame[ctrl.led]);
  });

  test("spectrum is a uniform rotating rainbow", () => {
    const renderWith = (colour: RGB, t: number, direction = 0): RGB[] => {
      const sim = new FirmwareSim(keys.length);
      return sim.render(
        "spectrum",
        t,
        keys,
        layout.led_count,
        colour,
        4,
        2,
        direction,
        0,
        false,
        base,
      );
    };
    const frame = renderWith([255, 255, 255], 0.2);
    const first = frame[keys[0].led].join(",");
    expect(keys.every((key) => frame[key.led].join(",") === first)).toBe(true);
    expect(renderWith([255, 0, 0], 0.2)).toEqual(renderWith([0, 0, 255], 0.2));
    expect(renderWith([255, 255, 255], 0.2)).not.toEqual(renderWith([255, 255, 255], 0.3));
    expect(renderWith([255, 255, 255], 0.2, 0)).not.toEqual(renderWith([255, 255, 255], 0.2, 1));
  });

  test("serpentine is a single-colour brightness wave or rainbow", () => {
    const single = new FirmwareSim(keys.length);
    const frame = single.render(
      "serpentine",
      0.2,
      keys,
      layout.led_count,
      [255, 0, 0],
      4,
      2,
      0,
      0,
      false,
      base,
    );
    const lit = keys.map((key) => frame[key.led]).filter((pixel) => pixel.some((c) => c > 0));
    expect(lit.length).toBeGreaterThan(0);
    expect(lit.every((pixel) => pixel[2] === 0 && pixel[1] <= pixel[0] * 0.3)).toBe(true);
    expect(new Set(lit.map((pixel) => pixel.join(","))).size).toBeGreaterThan(1);

    const rainbow = new FirmwareSim(keys.length);
    const colours = rainbow.render(
      "serpentine",
      0.2,
      keys,
      layout.led_count,
      [255, 64, 0],
      4,
      2,
      0,
      0,
      true,
      base,
    );
    expect(new Set(keys.map((key) => colours[key.led].join(","))).size).toBeGreaterThan(8);
  });

  test("flowers keys follow firmware key order", () => {
    const renderWith = (colour: RGB): RGB[] => {
      const sim = new FirmwareSim(keys.length);
      return sim.render("flowers", 0.2, keys, layout.led_count, colour, 4, 2, 0, 0, false, base);
    };
    const frame = renderWith([255, 255, 255]);
    expect(frame).toEqual(renderWith([255, 0, 0]));
    expect(new Set(keys.map((key) => frame[key.led].join(","))).size).toBeGreaterThan(10);
    const later = new FirmwareSim(keys.length).render(
      "flowers",
      0.4,
      keys,
      layout.led_count,
      [255, 255, 255],
      4,
      2,
      0,
      0,
      false,
      base,
    );
    expect(frame).not.toEqual(later);
  });

  test("speed is concentric rainbow rings", () => {
    const renderWith = (colour: RGB, direction = 0): RGB[] => {
      const sim = new FirmwareSim(keys.length);
      return sim.render(
        "speed",
        0.2,
        keys,
        layout.led_count,
        colour,
        4,
        2,
        direction,
        0,
        false,
        base,
      );
    };
    const frame = renderWith([255, 255, 255]);
    expect(frame).toEqual(renderWith([255, 0, 0]));
    const byLabel = (label: string): RGB => frame[keys.find((key) => key.label === label)!.led];
    const u = byLabel("U");
    const right = byLabel("Right");
    const ring = ["I", "Y", "J", "7", "8", "H"].map(byLabel);
    expect(ring.every((pixel) => pixel.join(",") === ring[0].join(","))).toBe(true);
    expect(u).not.toEqual(ring[0]);
    expect(right).not.toEqual(ring[0]);
    expect(renderWith([255, 255, 255], 0)).not.toEqual(renderWith([255, 255, 255], 1));
  });

  test("wave is a moving diagonal fade", () => {
    const sim = new FirmwareSim(keys.length);
    let maxLit = 0;
    let changed = false;
    let previous: RGB[] | undefined;
    for (let step = 0; step < 90; step++) {
      const t = step / 30;
      const frame = render(sim, "wave", t, [255, 255, 255]);
      if (step === 0) {
        expect(frame.every((pixel) => pixel.every((channel) => channel === 0))).toBe(true);
      }
      const lit = frame.filter((pixel) => pixel.some((channel) => channel > 0));
      maxLit = Math.max(maxLit, lit.length);
      expect(lit.every((pixel) => pixel[0] === pixel[1] && pixel[1] === pixel[2])).toBe(true);
      if (previous)
        changed ||= previous.some((pixel, index) => pixel.join() !== frame[index].join());
      previous = frame;
    }
    expect(maxLit).toBeGreaterThan(20);
    expect(changed).toBe(true);
  });

  test("cartoon runs the firmware cycle", () => {
    const sim = new FirmwareSim(keys.length);
    const firstLit = new Map<string, number>();
    const targets = ["Esc", "J", "F9", "Ctrl"];
    const targetKeys = targets.map((label) => keys.find((key) => key.label === label)!);
    let changed = false;
    let previous: RGB[] | undefined;
    for (let step = 0; step < 120; step++) {
      const t = step / 30;
      const frame = render(sim, "cartoon", t, [255, 255, 255]);
      for (let index = 0; index < targets.length; index++) {
        const key = targetKeys[index];
        if (!firstLit.has(targets[index]) && frame[key.led].some((channel) => channel > 10)) {
          firstLit.set(targets[index], t);
        }
      }
      if (previous)
        changed ||= previous.some((pixel, index) => pixel.join() !== frame[index].join());
      previous = frame;
    }
    expect(changed).toBe(true);
    expect(firstLit.get("Esc")!).toBeLessThan(firstLit.get("J")!);
    expect(firstLit.get("J")!).toBeLessThan(firstLit.get("F9")!);
  });
});
