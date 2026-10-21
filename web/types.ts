export type DeviceKind = "legacy" | "v2";

export interface KeyLayout {
  name: string;
  label: string;
  led: number;
  x: number;
  y: number;
  w: number;
  h: number;
  slot: number;
}

export interface KeyboardCanvas {
  width: number;
  height: number;
  origin_x: number;
  origin_y: number;
}

export interface V2Layout {
  vid: number;
  pid: number;
  usage_page: number;
  usage: number;
  report_id: number;
  packet_size: number;
  map_size: number;
  note: string;
}

export interface KeyboardLayout {
  model: string;
  source: string;
  vid: number;
  pid: number;
  led_count: number;
  group_size: number;
  group_count: number;
  canvas: KeyboardCanvas;
  keys: KeyLayout[];
  v2: V2Layout;
  duplicate_leds: number[];
  unused_leds: number[];
}
