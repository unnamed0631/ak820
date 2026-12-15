use serde::Deserialize;
use std::collections::HashMap;
use std::time::{Duration, Instant};

const fn rgb(r: u8, g: u8, b: u8) -> Rgb {
    Rgb { r, g, b }
}

pub const PALETTE: [Rgb; 16] = [
    rgb(255, 45, 85),
    rgb(255, 122, 0),
    rgb(255, 214, 10),
    rgb(52, 199, 89),
    rgb(0, 212, 170),
    rgb(0, 176, 255),
    rgb(94, 92, 230),
    rgb(191, 90, 242),
    rgb(255, 79, 216),
    rgb(255, 255, 255),
    rgb(184, 192, 204),
    rgb(107, 114, 128),
    rgb(58, 63, 75),
    rgb(16, 18, 22),
    rgb(255, 159, 10),
    rgb(48, 209, 88),
];

pub const FIRMWARE_MODES: [&str; 19] = [
    "corrugated",
    "cloud",
    "serpentine",
    "spectrum",
    "breath",
    "normal",
    "reaction",
    "ripples",
    "traverse",
    "stars",
    "flowers",
    "roll",
    "wave",
    "cartoon",
    "rain",
    "scan",
    "surmount",
    "speed",
    "custom",
];

pub const FIRMWARE_MODE_IDS: [u8; 19] = [
    0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10,
    0x11, 0x12, 0x14,
];

pub fn firmware_mode_id(name: &str) -> u8 {
    FIRMWARE_MODES
        .iter()
        .position(|candidate| *candidate == name)
        .map(|index| FIRMWARE_MODE_IDS[index])
        .unwrap_or(0x06)
}

pub fn firmware_mode_name(id: u8) -> String {
    FIRMWARE_MODE_IDS
        .iter()
        .position(|candidate| *candidate == id)
        .map(|index| FIRMWARE_MODES[index].to_string())
        .unwrap_or_else(|| format!("0x{id:02x}"))
}

pub fn mode_direction_labels(name: &str) -> Option<(&'static str, &'static str)> {
    match firmware_mode_id(name) {
        0x03 => Some(("Clockwise", "Anticlockwise")),
        0x0C => Some(("Top to bottom", "Bottom to top")),
        0x12 => Some(("Outside in", "Inside out")),
        _ => None,
    }
}

pub fn mode_supports_variant(name: &str) -> bool {
    firmware_mode_id(name) == 0x11
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct Rgb {
    pub r: u8,
    pub g: u8,
    pub b: u8,
}

impl Rgb {
    pub const BLACK: Self = Self { r: 0, g: 0, b: 0 };
    pub const WHITE: Self = Self {
        r: 255,
        g: 255,
        b: 255,
    };

    pub fn hex(self) -> String {
        format!("#{:02x}{:02x}{:02x}", self.r, self.g, self.b)
    }

    pub fn luminance(self) -> f32 {
        (self.r as f32 * 299.0 + self.g as f32 * 587.0 + self.b as f32 * 114.0) / 1000.0
    }

    pub fn label_color(self) -> u32 {
        if self.luminance() > 145.0 {
            0x111317
        } else {
            0xF1F4F8
        }
    }
}

pub fn scale_channel(value: u8, alpha: u8) -> u8 {
    (((value as u32 * alpha as u32) >> 8).min(0xF7)) as u8
}

pub fn parse_hex(value: &str) -> Option<Rgb> {
    let mut digits: String = value.trim().trim_start_matches('#').chars().collect();
    if digits.len() == 3 {
        digits = digits.chars().flat_map(|c| [c, c]).collect();
    }
    if digits.len() != 6 || !digits.chars().all(|c| c.is_ascii_hexdigit()) {
        return None;
    }
    Some(Rgb {
        r: u8::from_str_radix(&digits[0..2], 16).ok()?,
        g: u8::from_str_radix(&digits[2..4], 16).ok()?,
        b: u8::from_str_radix(&digits[4..6], 16).ok()?,
    })
}

pub fn hsv_to_rgb(h: f32, s: f32, v: f32) -> Rgb {
    let hh = ((h % 360.0) + 360.0) % 360.0 / 60.0;
    let c = v * s;
    let x = c * (1.0 - ((hh % 2.0) - 1.0).abs());
    let m = v - c;
    let (r, g, b) = if hh < 1.0 {
        (c, x, 0.0)
    } else if hh < 2.0 {
        (x, c, 0.0)
    } else if hh < 3.0 {
        (0.0, c, x)
    } else if hh < 4.0 {
        (0.0, x, c)
    } else if hh < 5.0 {
        (x, 0.0, c)
    } else {
        (c, 0.0, x)
    };
    let to_u8 = |value: f32| ((value + m) * 255.0).round().clamp(0.0, 255.0) as u8;
    Rgb {
        r: to_u8(r),
        g: to_u8(g),
        b: to_u8(b),
    }
}

#[derive(Clone, Debug, Deserialize)]
pub struct KeyLayout {
    pub name: String,
    pub label: String,
    pub led: u16,
    pub slot: u16,
    pub x: f32,
    pub y: f32,
    pub w: f32,
    pub h: f32,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Canvas {
    pub width: f32,
    pub height: f32,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Layout {
    pub led_count: usize,
    pub canvas: Canvas,
    pub keys: Vec<KeyLayout>,
}

impl Layout {
    pub fn load() -> Result<Self, String> {
        serde_json::from_str(include_str!("../../data/layout.json"))
            .map_err(|error| format!("layout error: {error}"))
    }
}

impl KeyLayout {
    pub fn short_label(&self) -> String {
        let label = if self.label.is_empty() {
            &self.name
        } else {
            &self.label
        };
        match label.as_str() {
            "BackSpace" => "Bksp".into(),
            "CapsLock" => "Caps".into(),
            "Rightshift" => "RShift".into(),
            "Right Ctrl" => "RCtrl".into(),
            "Right Alt" => "RAlt".into(),
            "PageUp" => "PgUp".into(),
            "PageDown" => "PgDn".into(),
            other if other.chars().count() > 9 => {
                format!("{}…", other.chars().take(8).collect::<String>())
            }
            other => other.to_string(),
        }
    }

    pub fn display_name(&self) -> String {
        if self.label.is_empty() {
            self.name.clone()
        } else {
            self.label.clone()
        }
    }
}

pub fn appearing_effect(
    effect: &str,
    t: f32,
    base: &HashMap<u16, Rgb>,
    led_count: usize,
    keys: &[KeyLayout],
    speed: f32,
) -> Vec<Rgb> {
    if effect == "off" {
        return vec![Rgb::BLACK; led_count];
    }
    if effect == "static" || effect == "screen" {
        return (0..led_count as u16)
            .map(|led| base.get(&led).copied().unwrap_or(Rgb::BLACK))
            .collect();
    }
    let max_x = keys
        .iter()
        .map(|key| key.x + key.w)
        .fold(1.0f32, f32::max)
        .max(1.0);
    let max_y = keys
        .iter()
        .map(|key| key.y + key.h)
        .fold(1.0f32, f32::max)
        .max(1.0);
    let mut pos = HashMap::new();
    for key in keys {
        pos.insert(key.led, (key.x / max_x, key.y / max_y));
    }
    let mut out = vec![Rgb::BLACK; led_count];
    match effect {
        "rainbow" => {
            let phase = t * 60.0 * speed;
            for (index, colour) in out.iter_mut().enumerate() {
                let hue = index as f32 * 360.0 / led_count.max(1) as f32 + phase;
                *colour = hsv_to_rgb(hue, 1.0, 1.0);
            }
        }
        "wave" => {
            let phase = t * 2.0 * speed;
            for (index, colour) in out.iter_mut().enumerate() {
                let (x, y) = pos.get(&(index as u16)).copied().unwrap_or((0.0, 0.0));
                let v = 0.35
                    + 0.65
                        * (0.5 + 0.5 * ((x * 2.0 + y) * std::f32::consts::PI * 2.0 - phase).sin());
                *colour = hsv_to_rgb((x * 240.0 + t * 30.0 * speed) % 360.0, 1.0, v);
            }
        }
        "breathe" => {
            let v = 0.15 + 0.85 * (0.5 + 0.5 * (t * 2.0 * speed).sin());
            for (index, colour) in out.iter_mut().enumerate() {
                let base = base.get(&(index as u16)).copied().unwrap_or(Rgb::BLACK);
                *colour = Rgb {
                    r: (base.r as f32 * v).round().clamp(0.0, 255.0) as u8,
                    g: (base.g as f32 * v).round().clamp(0.0, 255.0) as u8,
                    b: (base.b as f32 * v).round().clamp(0.0, 255.0) as u8,
                };
            }
        }
        "scan" => {
            let head = (t * 0.45 * speed) % 1.2 - 0.1;
            for (index, colour) in out.iter_mut().enumerate() {
                let (x, _) = pos.get(&(index as u16)).copied().unwrap_or((0.5, 0.5));
                let v = (1.0 - (x - head).abs() / 0.18).max(0.0);
                *colour = hsv_to_rgb(200.0 + 60.0 * v, 1.0, v);
            }
        }
        _ => {
            for (index, colour) in out.iter_mut().enumerate() {
                *colour = base.get(&(index as u16)).copied().unwrap_or(Rgb::BLACK);
            }
        }
    }
    out
}

const FIRMWARE_RATE: [f32; 5] = [2.0, 1.4, 1.0, 0.7, 0.45];
const FW_TICK: f32 = 0.0006;

// Firmware V0103 tables used by the firmware-effect simulation (see reverse-engineered layout).
const SLOT_ORDER: [u8; 91] = [
    114, 96, 88, 80, 72, 64, 56, 48, 40, 32, 24, 16, 8, 0, 1, 2, 3, 4, 5, 13, 21, 29, 37, 45, 53,
    61, 69, 77, 85, 93, 109, 117, 125, 123, 115, 122, 121, 105, 119, 97, 89, 81, 73, 65, 57, 49,
    41, 33, 25, 17, 9, 10, 11, 12, 20, 28, 36, 44, 52, 60, 68, 76, 84, 92, 100, 108, 116, 106, 107,
    98, 90, 82, 74, 66, 58, 50, 42, 34, 26, 18, 19, 27, 35, 43, 51, 59, 67, 75, 83, 91, 99,
];

const MATRIX_SLOTS: [u8; 138] = [
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 0, 1, 2, 3, 4, 5, 8, 9, 10, 11, 12,
    13, 16, 17, 18, 19, 20, 21, 24, 25, 26, 27, 28, 255, 32, 33, 34, 35, 36, 255, 40, 41, 42, 43,
    44, 255, 48, 49, 50, 51, 52, 45, 56, 57, 58, 59, 60, 255, 64, 65, 66, 67, 68, 255, 72, 73, 74,
    75, 76, 77, 80, 81, 82, 83, 84, 85, 88, 89, 90, 91, 92, 93, 96, 97, 98, 99, 100, 255, 255, 105,
    255, 255, 108, 109, 114, 105, 106, 107, 255, 117, 255, 255, 255, 255, 116, 125, 255, 121, 122,
    115, 123, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255,
    255, 255, 255, 255, 255, 255, 255, 255,
];

const SERP_BRIGHT: [u8; 96] = [
    22, 24, 27, 30, 33, 36, 39, 42, 45, 49, 53, 57, 61, 65, 69, 73, 77, 81, 85, 89, 94, 99, 104,
    109, 114, 119, 124, 129, 134, 140, 146, 152, 158, 164, 170, 176, 182, 188, 194, 200, 206, 213,
    220, 227, 234, 241, 248, 255, 255, 248, 241, 234, 227, 220, 213, 206, 200, 194, 188, 182, 176,
    170, 164, 158, 152, 146, 140, 134, 129, 124, 119, 114, 109, 104, 99, 94, 89, 85, 81, 77, 73,
    69, 65, 61, 57, 53, 49, 45, 42, 39, 36, 33, 30, 27, 24, 22,
];

const CARTOON_GROUPS: [u8; 120] = [
    0, 255, 255, 255, 255, 255, 8, 125, 255, 255, 255, 255, 16, 117, 255, 255, 255, 255, 24, 109,
    1, 255, 255, 255, 32, 93, 9, 255, 255, 255, 40, 85, 17, 115, 255, 255, 48, 77, 25, 116, 2, 255,
    56, 255, 33, 255, 10, 255, 64, 255, 41, 108, 18, 99, 49, 92, 26, 122, 57, 84, 34, 106, 65, 76,
    42, 91, 73, 68, 50, 83, 81, 60, 58, 75, 74, 59, 67, 66, 57, 76, 65, 68, 73, 60, 81, 51, 82, 50,
    75, 57, 76, 65, 68, 81, 60, 73, 51, 82, 50, 75, 58, 67, 66, 59, 74, 58, 67, 66, 59, 82, 255,
    255, 255, 255, 255, 255, 255, 255, 255, 255,
];

const CARTOON_PAIRS: [u8; 32] = [
    57, 76, 65, 68, 73, 60, 81, 51, 82, 50, 75, 57, 76, 65, 68, 81, 60, 73, 51, 82, 50, 75, 58, 67,
    66, 59, 74, 58, 67, 66, 59, 82,
];

fn fw_palette(index: i64) -> [f32; 3] {
    hsv01(index.rem_euclid(192) as f32 / 192.0, 1.0, 1.0)
}

fn fw_phase_decay(phase: &mut [u8; 128]) {
    for value in phase.iter_mut() {
        let p = *value;
        if p == 0 || p == 0xFF {
            continue;
        }
        *value = if p >= 0x80 {
            p - 6
        } else if p >= 0x40 {
            p - 5
        } else if p >= 0x20 {
            p - 4
        } else if p >= 0x10 {
            p - 3
        } else if p >= 0x08 {
            p - 2
        } else {
            p - 1
        };
    }
}

fn fw_scan_bitmap(wave: &[[u8; 23]; 4], phase: &mut [u8; 128]) {
    for col in 0..23 {
        let bits = wave[0][col] | wave[1][col] | wave[2][col] | wave[3][col];
        for row in 0..6 {
            if bits & (1 << row) != 0 {
                let slot = MATRIX_SLOTS[col * 6 + row] as usize;
                if slot < 128 {
                    phase[slot] = 0xFE;
                }
            }
        }
    }
}

fn fw_wave_transform(wave: &mut [[u8; 23]; 4]) {
    let old = *wave;
    for i in 0..23 {
        let a_next = if i + 1 < 23 { old[0][i + 1] } else { 0 };
        let d_next = if i + 1 < 23 { old[3][i + 1] } else { 0 };
        let b_prev = if i > 0 { old[1][i - 1] } else { 0 };
        let c_prev = if i > 0 { old[2][i - 1] } else { 0 };
        wave[0][i] = (old[0][i] >> 1) | a_next;
        wave[3][i] = (old[3][i] << 1) | d_next;
        wave[1][i] = (old[1][i] >> 1) | b_prev;
        wave[2][i] = (old[2][i] << 1) | c_prev;
    }
}

fn fw_seed_bitmap(wave: &mut [[u8; 23]; 4], slot: u8) {
    for (cell, &value) in MATRIX_SLOTS.iter().enumerate() {
        if value == slot {
            let col = cell / 6;
            let row = cell % 6;
            let bit = 1u8 << row;
            for plane in wave.iter_mut() {
                plane[col] |= bit;
            }
        }
    }
}

fn fw_speed_ring(key: &KeyLayout, keys: &[KeyLayout]) -> i64 {
    let Some(center) = keys.iter().find(|candidate| candidate.label == "U") else {
        return 0;
    };
    let ux = center.x + center.w / 2.0;
    let uy = center.y + center.h / 2.0;
    let dx = key.x + key.w / 2.0 - ux;
    let dy = key.y + key.h / 2.0 - uy;
    let distance = (dx * dx + dy * dy).sqrt();
    const BOUNDS: [f32; 9] = [14.5, 41.3, 71.3, 96.2, 119.8, 151.0, 185.5, 206.1, 239.7];
    BOUNDS.iter().filter(|&&bound| distance > bound).count() as i64
}

fn rgb_to_f(colour: Rgb) -> [f32; 3] {
    [
        colour.r as f32 / 255.0,
        colour.g as f32 / 255.0,
        colour.b as f32 / 255.0,
    ]
}

fn hsv01(hue: f32, saturation: f32, value: f32) -> [f32; 3] {
    rgb_to_f(hsv_to_rgb(hue * 360.0, saturation, value))
}

fn scale3(colour: [f32; 3], factor: f32) -> [f32; 3] {
    [colour[0] * factor, colour[1] * factor, colour[2] * factor]
}

fn max3(a: [f32; 3], b: [f32; 3]) -> [f32; 3] {
    [a[0].max(b[0]), a[1].max(b[1]), a[2].max(b[2])]
}

fn hue_of(colour: Rgb) -> f32 {
    let r = colour.r as f32 / 255.0;
    let g = colour.g as f32 / 255.0;
    let b = colour.b as f32 / 255.0;
    let max = r.max(g).max(b);
    let min = r.min(g).min(b);
    let delta = max - min;
    if delta <= f32::EPSILON {
        return 0.0;
    }
    let hue = if max == r {
        60.0 * (((g - b) / delta) % 6.0)
    } else if max == g {
        60.0 * ((b - r) / delta + 2.0)
    } else {
        60.0 * ((r - g) / delta + 4.0)
    };
    hue.rem_euclid(360.0)
}

#[derive(Clone, Copy)]
struct RainDrop {
    column: f32,
    head: f32,
    speed: f32,
    hue: f32,
}

/// Stateful approximation of the keyboard's built-in firmware lighting effects.
/// Ported from the observed behaviour documented by evision-rgb.
pub struct FirmwareSim {
    last_t: f32,
    initialized: bool,
    mode: String,
    pressed: Vec<f32>,
    press_xy: Vec<(f32, f32, f32)>,
    sparks: Vec<f32>,
    spark_colours: Vec<[f32; 3]>,
    drops: Vec<RainDrop>,
    rng: u32,
    phase: [u8; 128],
    hue_table: [u8; 128],
    wave: [[u8; 23]; 4],
    timer_a: u32,
    timer_b: u32,
    tick_carry: f32,
    cartoon_state: u8,
    cartoon_index: u8,
    cartoon_hue: u8,
}

impl FirmwareSim {
    pub fn new(key_count: usize) -> Self {
        Self {
            last_t: 0.0,
            initialized: false,
            mode: String::new(),
            pressed: vec![f32::NEG_INFINITY; key_count],
            press_xy: Vec::new(),
            sparks: vec![0.0; key_count],
            spark_colours: vec![[1.0; 3]; key_count],
            drops: Vec::new(),
            rng: 0x9e37_79b9,
            phase: [0; 128],
            hue_table: [0; 128],
            wave: [[0; 23]; 4],
            timer_a: 0,
            timer_b: 0,
            tick_carry: 0.0,
            cartoon_state: 0,
            cartoon_index: 0,
            cartoon_hue: 0,
        }
    }

    fn cartoon_spawn(&mut self, slot: u8, random: bool) {
        if slot >= 128 {
            return;
        }
        self.phase[slot as usize] = 0xFE;
        if random {
            self.cartoon_hue = self.cartoon_hue.wrapping_add(0x0B);
            self.hue_table[slot as usize] = self.cartoon_hue;
        } else {
            self.hue_table[slot as usize] = 0;
        }
    }

    fn cartoon_step(&mut self, random: bool) {
        match self.cartoon_state {
            0 => {
                let base = self.cartoon_index as usize * 6;
                for offset in 0..6 {
                    let slot = CARTOON_GROUPS[base + offset];
                    self.cartoon_spawn(slot, random);
                }
                self.cartoon_index += 1;
                if self.cartoon_index >= 20 {
                    self.cartoon_index = 0;
                    self.cartoon_state = 1;
                }
            }
            1 => {
                if self.cartoon_index < 31 {
                    let pair = (self.cartoon_index & 0x0F) as usize;
                    let first = CARTOON_PAIRS[pair * 2];
                    let second = CARTOON_PAIRS[pair * 2 + 1];
                    self.cartoon_spawn(first, random);
                    self.cartoon_spawn(second, random);
                    self.cartoon_index += 1;
                } else if self.phase[0x42] == 0 {
                    self.cartoon_state = 2;
                    self.cartoon_index = 0;
                }
            }
            2 => {
                fw_seed_bitmap(&mut self.wave, 0x42);
                self.cartoon_state = 3;
            }
            3 => {
                fw_scan_bitmap(&self.wave, &mut self.phase);
                fw_wave_transform(&mut self.wave);
                if self.phase[5] != 0 {
                    self.cartoon_state = 4;
                }
            }
            4 => {
                if self.phase[5] == 0 {
                    self.cartoon_state = 0;
                    self.cartoon_index = 0;
                }
            }
            _ => {}
        }
    }

    fn rand01(&mut self) -> f32 {
        let mut x = self.rng;
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        self.rng = x;
        (x as f64 / u32::MAX as f64) as f32
    }

    pub fn press_led(&mut self, led: u16, t: f32, keys: &[KeyLayout]) {
        let Some(index) = keys.iter().position(|key| key.led == led) else {
            return;
        };
        let max_x = keys
            .iter()
            .map(|key| key.x + key.w)
            .fold(1.0f32, f32::max)
            .max(1.0);
        let max_y = keys
            .iter()
            .map(|key| key.y + key.h)
            .fold(1.0f32, f32::max)
            .max(1.0);
        let key = &keys[index];
        let x = (key.x + key.w / 2.0) / max_x;
        let y = (key.y + key.h / 2.0) / max_y * 0.35;
        if index < self.pressed.len() {
            self.pressed[index] = t;
        }
        self.press_xy.push((t, x, y));
        if self.press_xy.len() > 128 {
            let drain = self.press_xy.len() - 128;
            self.press_xy.drain(0..drain);
        }
    }

    /// Render one frame of the selected firmware mode. `mode`, `t` use the
    /// preview clock; reactive modes stay dark until `press_led` is called.
    #[allow(clippy::too_many_arguments)]
    pub fn render(
        &mut self,
        mode: &str,
        t: f32,
        keys: &[KeyLayout],
        led_count: usize,
        colour: Rgb,
        brightness: u8,
        speed: u8,
        direction: u8,
        variant: u8,
        random: bool,
        base: &HashMap<u16, Rgb>,
    ) -> Vec<Rgb> {
        if mode != self.mode {
            self.mode = mode.to_string();
            self.pressed.fill(f32::NEG_INFINITY);
            self.press_xy.clear();
            self.drops.clear();
            self.sparks.fill(0.0);
            self.spark_colours.fill([1.0; 3]);
            self.phase.fill(0);
            self.hue_table.fill(0);
            self.wave = [[0; 23]; 4];
            self.timer_a = 0;
            self.timer_b = 0;
            self.tick_carry = 0.0;
            self.cartoon_state = 0;
            self.cartoon_index = 0;
            self.cartoon_hue = 0;
            if mode == "wave" {
                for plane in self.wave.iter_mut() {
                    plane[9] = 0x40;
                }
                for (slot, hue) in self.hue_table.iter_mut().enumerate() {
                    *hue = ((slot as u32 * 53 + 17) % 192) as u8;
                }
            }
            self.last_t = t;
        }
        if !self.initialized {
            self.initialized = true;
            self.last_t = t;
        }
        let dt = (t - self.last_t).max(0.0);
        self.last_t = t;
        let sp = speed.min(4) as u32;
        let rate = FIRMWARE_RATE[speed.min(4) as usize];
        let level = 0.2 + 0.8 * brightness.min(4) as f32 / 4.0;
        let colour_f = rgb_to_f(colour);
        let hue0 = hue_of(colour) / 360.0;
        let colour_at = |random: bool, k: f32| -> [f32; 3] {
            if random {
                hsv01(hue0 + 0.37 * k.floor(), 1.0, 1.0)
            } else {
                colour_f
            }
        };
        let max_x = keys
            .iter()
            .map(|key| key.x + key.w)
            .fold(1.0f32, f32::max)
            .max(1.0);
        let max_y = keys
            .iter()
            .map(|key| key.y + key.h)
            .fold(1.0f32, f32::max)
            .max(1.0);
        let positions: Vec<(f32, f32, f32)> = keys
            .iter()
            .map(|key| {
                let x = (key.x + key.w / 2.0) / max_x;
                let y = (key.y + key.h / 2.0) / max_y;
                (x, y, y * 0.35)
            })
            .collect();

        if mode == "rain" {
            let spawn_chance = dt * 2.5 * rate;
            if !positions.is_empty() && self.rand01() < spawn_chance {
                let pick = (self.rand01() * positions.len() as f32) as usize;
                let column = positions[pick.min(positions.len() - 1)].0;
                let drop_speed = 0.9 + 0.4 * self.rand01();
                let hue = self.rand01();
                self.drops.push(RainDrop {
                    column,
                    head: -0.05,
                    speed: drop_speed,
                    hue,
                });
            }
            for drop in &mut self.drops {
                drop.head += dt * drop.speed * rate;
            }
            self.drops.retain(|drop| drop.head < 1.4);
        }
        if mode == "stars" {
            let decay = (-dt * 2.5 * rate).exp();
            for spark in &mut self.sparks {
                *spark *= decay;
            }
            let chance = dt * 0.25 * rate;
            for index in 0..keys.len() {
                if self.rand01() < chance {
                    self.sparks[index] = 1.0;
                    self.spark_colours[index] = if random {
                        hsv01(self.rand01(), 1.0, 1.0)
                    } else {
                        colour_f
                    };
                }
            }
        }

        if mode == "wave" || mode == "cartoon" {
            self.tick_carry += dt;
            let mut ticks = (self.tick_carry / FW_TICK).floor() as u32;
            if ticks > 10_000 {
                ticks = 10_000;
                self.tick_carry = 0.0;
            } else {
                self.tick_carry -= ticks as f32 * FW_TICK;
            }
            for _ in 0..ticks {
                if mode == "wave" {
                    let bits =
                        self.wave[0][9] | self.wave[1][9] | self.wave[2][9] | self.wave[3][9];
                    if bits == 0x01 || bits == 0x40 {
                        for plane in self.wave.iter_mut() {
                            plane[9] |= bits;
                        }
                    }
                    self.timer_a += 1;
                    self.timer_b += 1;
                    if self.timer_a >= 25 * sp + 50 {
                        self.timer_a = 0;
                        fw_scan_bitmap(&self.wave, &mut self.phase);
                        fw_wave_transform(&mut self.wave);
                    }
                    if self.timer_b >= 2 * (sp + 2) {
                        self.timer_b = 0;
                        fw_phase_decay(&mut self.phase);
                    }
                } else {
                    self.timer_b += 1;
                    self.timer_a += 1;
                    if self.timer_b >= 2 * (sp + 2) {
                        self.timer_b = 0;
                        fw_phase_decay(&mut self.phase);
                    }
                    if self.timer_a >= 20 * (sp + 1) {
                        self.timer_a = 0;
                        self.cartoon_step(random);
                    }
                }
            }
        }

        let key_orders: Vec<usize> = keys
            .iter()
            .map(|key| {
                SLOT_ORDER
                    .iter()
                    .position(|&slot| slot as u16 == key.slot)
                    .unwrap_or(0)
            })
            .collect();
        let speed_rings: Vec<i64> = if mode == "speed" {
            keys.iter().map(|key| fw_speed_ring(key, keys)).collect()
        } else {
            Vec::new()
        };
        let spectrum_interval = FW_TICK * (40.0 * sp as f32 + 60.0);
        let spectrum_steps = (t.max(0.0) / spectrum_interval).floor() as i64;
        let spectrum_phase = if direction == 0 {
            -spectrum_steps
        } else {
            spectrum_steps
        };
        let serpentine_interval = FW_TICK * (5.0 * sp as f32 + 5.0);
        let serpentine_steps = (t.max(0.0) / serpentine_interval).floor() as i64;
        let serpentine_base = if direction == 0 {
            -serpentine_steps
        } else {
            serpentine_steps
        };
        let speed_interval = FW_TICK * 20.0;
        let speed_steps = (t.max(0.0) / speed_interval).floor() as i64;
        let speed_base = if direction == 0 {
            -speed_steps
        } else {
            speed_steps
        };
        let flower_interval = FW_TICK * (5.0 * sp as f32 + 25.0);
        let flower_steps = (t.max(0.0) / flower_interval).floor() as i64;

        let mut out = vec![Rgb::BLACK; led_count];
        for (index, key) in keys.iter().enumerate() {
            let (cx, cy, yy) = positions[index];
            let x = if direction == 1 { 1.0 - cx } else { cx };
            let slot = key.slot as usize;
            let mut result = [0.0f32; 3];
            match mode {
                "custom" => {
                    result = rgb_to_f(base.get(&key.led).copied().unwrap_or(Rgb::BLACK));
                }
                "normal" => result = colour_at(random, t * rate / 4.0),
                "breath" => {
                    let period = 4.0 / rate;
                    let v = 0.5 - 0.5 * (std::f32::consts::TAU * t / period).cos();
                    result = scale3(colour_at(random, t / period), v);
                }
                "corrugated" => result = hsv01(x * 0.9 - t * 0.35 * rate, 1.0, 1.0),
                "wave" => {
                    let p = self.phase.get(slot).copied().unwrap_or(0);
                    if p != 0 {
                        let base = if random {
                            let hue = self.hue_table.get(slot).copied().unwrap_or(0) as f32;
                            hsv01(hue / 192.0, 1.0, 1.0)
                        } else {
                            colour_f
                        };
                        result = scale3(base, p as f32 / 255.0);
                    }
                }
                "spectrum" => result = fw_palette(spectrum_phase),
                "roll" => {
                    let roll_y = if direction == 1 { 1.0 - cy } else { cy };
                    result = hsv01(roll_y * 0.8 - t * 0.3 * rate, 1.0, 1.0);
                }
                "speed" => {
                    let ring = speed_rings.get(index).copied().unwrap_or(0);
                    result = fw_palette(speed_base + 16 * (ring + 1));
                }
                "serpentine" => {
                    if random {
                        let phase =
                            (serpentine_base + 5 * key_orders[index] as i64).rem_euclid(192);
                        result = fw_palette(phase);
                    } else {
                        let phase = (serpentine_base + 5 * key_orders[index] as i64).rem_euclid(96);
                        let brightness = SERP_BRIGHT[phase as usize] as f32 / 255.0;
                        result = scale3(colour_f, brightness);
                    }
                }
                "flowers" => {
                    let hue = (33 * (key_orders[index] as i64 + 1) + flower_steps).rem_euclid(192);
                    result = fw_palette(hue);
                }
                "cloud" => {
                    let n = ((x * 6.0 + t * 0.7 * rate).sin()
                        + (yy * 14.0 - t * 0.5 * rate).sin()
                        + ((x + yy) * 4.0 + t * 0.3 * rate).sin())
                        / 3.0;
                    result = hsv01(0.5 + n * 0.5 + t * 0.05 * rate, 1.0, 0.6 + 0.4 * n.abs());
                }
                "traverse" => {
                    let presses: Vec<(f32, f32, f32)> = self
                        .press_xy
                        .iter()
                        .copied()
                        .filter(|press| t - press.0 < 2.0)
                        .collect();
                    for (t0, px, py) in presses {
                        let age = t - t0;
                        if (yy - py).abs() >= 0.02 {
                            continue;
                        }
                        let dx = (cx - px).abs();
                        let front = age * 0.9 * rate;
                        let trail = if dx <= front {
                            (-(front - dx) / 0.15).exp()
                        } else {
                            0.0
                        };
                        let v = trail * (1.0 - age / 2.0).max(0.0);
                        let col = if random {
                            hsv01(cx * 0.8 + age, 1.0, 1.0)
                        } else {
                            colour_f
                        };
                        result = max3(result, scale3(col, v));
                    }
                }
                "scan" => {
                    let raw = (t * 0.5 * rate) % 2.0;
                    let pos = if raw <= 1.0 { raw } else { 2.0 - raw };
                    let band = (-((x - pos) / 0.07).powi(2)).exp();
                    let col = if random {
                        hsv01(t * 0.1, 1.0, 1.0)
                    } else {
                        colour_f
                    };
                    result = scale3(col, band);
                }
                "cartoon" => {
                    let p = self.phase.get(slot).copied().unwrap_or(0);
                    if p != 0 {
                        let base = if random {
                            let hue = self.hue_table.get(slot).copied().unwrap_or(0) as f32;
                            hsv01((hue % 192.0) / 192.0, 1.0, 1.0)
                        } else {
                            colour_f
                        };
                        result = scale3(base, p as f32 / 255.0);
                    }
                }
                "rain" => {
                    for drop in &self.drops {
                        if (cx - drop.column).abs() >= 0.04 {
                            continue;
                        }
                        let above = drop.head - cy;
                        if !(-0.05..0.35).contains(&above) {
                            continue;
                        }
                        let v = (-above.max(0.0) / 0.12).exp();
                        let col = if random {
                            hsv01(drop.hue, 1.0, 1.0)
                        } else {
                            colour_f
                        };
                        result = max3(result, scale3(col, v));
                    }
                }
                "stars" => {
                    let spark = self.sparks.get(index).copied().unwrap_or(0.0);
                    let col = self.spark_colours.get(index).copied().unwrap_or(colour_f);
                    result = scale3(col, spark);
                }
                "surmount" => {
                    let preset = match variant.min(3) {
                        0 => [1.0, 0.6, 0.75],
                        1 => [
                            (colour_f[0] + 1.0) / 2.0,
                            (colour_f[1] + 1.0) / 2.0,
                            (colour_f[2] + 1.0) / 2.0,
                        ],
                        2 => scale3(colour_f, 0.55),
                        _ => colour_f,
                    };
                    result = preset;
                }
                "reaction" | "ripples" => {
                    let pressed = self
                        .pressed
                        .get(index)
                        .copied()
                        .unwrap_or(f32::NEG_INFINITY);
                    let flash = (-(t - pressed).max(0.0) * 2.5 * rate).exp();
                    let mut frame = scale3(colour_at(random, t), flash);
                    if mode == "ripples" {
                        let presses: Vec<(f32, f32, f32)> = self
                            .press_xy
                            .iter()
                            .copied()
                            .filter(|press| t - press.0 < 1.5)
                            .collect();
                        for (t0, px, py) in presses {
                            let age = t - t0;
                            let d = ((cx - px).powi(2) + (yy - py).powi(2)).sqrt();
                            let ring = (-((d - age * 0.9 * rate) / 0.06).powi(2)).exp()
                                * (1.0 - age / 1.5).max(0.0);
                            frame = max3(frame, scale3(colour_at(random, t), ring));
                        }
                    }
                    if t - pressed > 5.0 || pressed.is_infinite() {
                        frame = [0.0; 3];
                    }
                    result = frame;
                }
                _ => result = colour_f,
            }
            let final_colour = [
                (result[0] * level).clamp(0.0, 1.0),
                (result[1] * level).clamp(0.0, 1.0),
                (result[2] * level).clamp(0.0, 1.0),
            ];
            if (key.led as usize) < out.len() {
                out[key.led as usize] = Rgb {
                    r: (final_colour[0] * 255.0).round() as u8,
                    g: (final_colour[1] * 255.0).round() as u8,
                    b: (final_colour[2] * 255.0).round() as u8,
                };
            }
        }
        out
    }
}

pub fn slot_frame(leds: &[Rgb], keys: &[KeyLayout], brightness: u8) -> Vec<u8> {
    let mut frame = vec![0u8; 3 * 128];
    for key in keys {
        let colour = leds.get(key.led as usize).copied().unwrap_or(Rgb::BLACK);
        let offset = key.slot as usize * 3;
        frame[offset] = scale_channel(colour.r, brightness);
        frame[offset + 1] = scale_channel(colour.g, brightness);
        frame[offset + 2] = scale_channel(colour.b, brightness);
    }
    frame
}

pub fn legacy_reports(leds: &[Rgb], brightness: u8) -> Vec<Vec<u8>> {
    const GROUP_SIZE: usize = 13;
    const BANKS: [u8; 2] = [0x22, 0x44];
    const CMD_BASE: [u8; 3] = [0xAA, 0xAB, 0xAC];
    let mut reports = Vec::new();
    let groups = leds.len().div_ceil(GROUP_SIZE);
    for group in 0..groups {
        let chunk = &leds[group * GROUP_SIZE..((group + 1) * GROUP_SIZE).min(leds.len())];
        for (channel, command) in CMD_BASE.iter().enumerate() {
            let values: Vec<u8> = (0..GROUP_SIZE)
                .map(|index| {
                    let colour = chunk.get(index).copied().unwrap_or(Rgb::BLACK);
                    let value = match channel {
                        0 => colour.r,
                        1 => colour.g,
                        _ => colour.b,
                    };
                    scale_channel(value, brightness)
                })
                .collect();
            for bank in BANKS {
                let mut first = vec![0u8; 17];
                first[0] = 0xFF;
                first[1] = bank;
                first[2] = *command;
                first[3] = 0;
                first[4..11].copy_from_slice(&values[0..7]);
                reports.push(first);
                let mut second = vec![0u8; 17];
                second[0] = 0xFF;
                second[1] = bank;
                second[2] = *command + 3;
                second[3] = 0;
                second[4..10].copy_from_slice(&values[7..13]);
                reports.push(second);
            }
        }
    }
    reports
}

pub struct ScreenSampler {
    from: Rgb,
    target: Rgb,
    started: Instant,
    initialized: bool,
    last_capture: Option<Instant>,
    last_error: Option<String>,
    last_error_logged: Option<Instant>,
}

impl ScreenSampler {
    pub fn new() -> Self {
        Self {
            from: Rgb::BLACK,
            target: Rgb::BLACK,
            started: Instant::now(),
            initialized: false,
            last_capture: None,
            last_error: None,
            last_error_logged: None,
        }
    }

    pub fn reset_timer(&mut self) {
        self.last_capture = None;
    }

    /// Return the current smoothed average screen colour and a throttled error.
    /// Captures at most once per `interval`; sparse sampling keeps capture cheap.
    pub fn frame(&mut self, now: Instant, interval: Duration) -> (Rgb, Option<String>) {
        // Keep transitions smooth even at fast capture intervals.
        let fade = interval.clamp(Duration::from_millis(300), Duration::from_secs(1));
        let due = self
            .last_capture
            .map(|last| now.duration_since(last) >= interval)
            .unwrap_or(true);
        if due {
            self.last_capture = Some(now);
            match capture_desktop() {
                Ok(frame) => {
                    let colour = average_colour(&frame);
                    self.last_error = None;
                    self.last_error_logged = None;
                    let captured_at = Instant::now();
                    if !self.initialized {
                        self.initialized = true;
                        self.from = colour;
                        self.target = colour;
                        self.started = captured_at;
                    } else if colour != self.target {
                        let current = self.current_value(captured_at, fade);
                        self.from = current;
                        self.target = colour;
                        self.started = captured_at;
                    }
                }
                Err(error) => {
                    self.last_error = Some(error);
                }
            }
        }

        let mut log_error = None;
        if let Some(error) = &self.last_error {
            let should_log = self
                .last_error_logged
                .map(|last| now.duration_since(last) >= Duration::from_secs(10))
                .unwrap_or(true);
            if should_log {
                self.last_error_logged = Some(now);
                let mut message = format!("screen capture: {error}");
                if message.chars().count() > 180 {
                    message = format!("{}...", message.chars().take(177).collect::<String>());
                }
                log_error = Some(message);
            }
        }
        (self.current_value(Instant::now(), fade), log_error)
    }

    fn current_value(&mut self, now: Instant, fade: Duration) -> Rgb {
        if !self.initialized || self.from == self.target {
            return self.target;
        }
        let elapsed = now.duration_since(self.started).as_secs_f32();
        let alpha = (elapsed / fade.as_secs_f32().max(0.001)).clamp(0.0, 1.0);
        if alpha >= 1.0 {
            self.from = self.target;
            return self.target;
        }
        blend_rgb(self.from, self.target, alpha)
    }
}

fn blend_rgb(from: Rgb, to: Rgb, alpha: f32) -> Rgb {
    let mix = |a: u8, b: u8| {
        (a as f32 + (b as f32 - a as f32) * alpha)
            .round()
            .clamp(0.0, 255.0) as u8
    };
    Rgb {
        r: mix(from.r, to.r),
        g: mix(from.g, to.g),
        b: mix(from.b, to.b),
    }
}

enum ScreenFrame {
    Raw {
        width: usize,
        height: usize,
        stride: usize,
        format: i64,
        data: Vec<u8>,
    },
    Image(image::RgbImage),
}

fn average_colour(frame: &ScreenFrame) -> Rgb {
    const COLUMNS: usize = 48;
    const ROWS: usize = 27;
    let mut sums = [0u64; 3];
    let mut count = 0u64;
    match frame {
        ScreenFrame::Raw {
            width,
            height,
            stride,
            format,
            data,
        } => {
            if *width == 0 || *height == 0 || *stride == 0 {
                return Rgb::BLACK;
            }
            let bytes_per_pixel = match format {
                13 => 3,
                4 | 5 | 6 | 16 | 17 | 18 | 19 | 20 | 21 => 4,
                _ => return Rgb::BLACK,
            };
            for row in 0..ROWS {
                let y = (row * *height / ROWS).min(height.saturating_sub(1));
                for column in 0..COLUMNS {
                    let x = (column * *width / COLUMNS).min(width.saturating_sub(1));
                    let offset = y * *stride + x * bytes_per_pixel;
                    if offset + bytes_per_pixel > data.len() {
                        continue;
                    }
                    let pixel = &data[offset..offset + bytes_per_pixel];
                    let (r, g, b) = match format {
                        13 | 16 | 17 => (pixel[0], pixel[1], pixel[2]),
                        _ => (pixel[2], pixel[1], pixel[0]),
                    };
                    sums[0] += r as u64;
                    sums[1] += g as u64;
                    sums[2] += b as u64;
                    count += 1;
                }
            }
        }
        ScreenFrame::Image(image) => {
            let (width, height) = (image.width() as usize, image.height() as usize);
            if width == 0 || height == 0 {
                return Rgb::BLACK;
            }
            for row in 0..ROWS {
                let y = (row * height / ROWS).min(height.saturating_sub(1)) as u32;
                for column in 0..COLUMNS {
                    let x = (column * width / COLUMNS).min(width.saturating_sub(1)) as u32;
                    let pixel = image.get_pixel(x, y);
                    sums[0] += pixel[0] as u64;
                    sums[1] += pixel[1] as u64;
                    sums[2] += pixel[2] as u64;
                    count += 1;
                }
            }
        }
    }
    if count == 0 {
        return Rgb::BLACK;
    }
    Rgb {
        r: (sums[0] / count) as u8,
        g: (sums[1] / count) as u8,
        b: (sums[2] / count) as u8,
    }
}

fn temp_capture_dir() -> std::path::PathBuf {
    let shm = std::path::PathBuf::from("/dev/shm");
    if shm.is_dir() {
        shm
    } else {
        std::env::temp_dir()
    }
}

fn capture_desktop() -> Result<ScreenFrame, String> {
    let mut errors = Vec::new();
    match capture_kwin_gdbus() {
        Ok(frame) => return Ok(frame),
        Err(error) => errors.push(format!("kwin: {error}")),
    }

    let path = temp_capture_dir().join(format!("ak820-gpui-screen-{}.png", std::process::id()));
    let path_str = path.to_string_lossy().to_string();
    let _ = std::fs::remove_file(&path);
    let attempts: [(&str, Vec<&str>); 2] = [
        ("grim", vec![&path_str]),
        ("import", vec!["-window", "root", &path_str]),
    ];
    for (program, args) in attempts {
        let status = std::process::Command::new(program).args(&args).status();
        match status {
            Ok(status) if status.success() && path.exists() => {
                let result = std::fs::read(&path)
                    .map_err(|error| error.to_string())
                    .and_then(|bytes| {
                        image::load_from_memory(&bytes)
                            .map(|image| ScreenFrame::Image(image.to_rgb8()))
                            .map_err(|error| error.to_string())
                    });
                let _ = std::fs::remove_file(&path);
                return result;
            }
            Ok(status) => errors.push(format!("{program}: exit {status}")),
            Err(error) => errors.push(format!("{program}: {error}")),
        }
    }
    Err(errors.join("; "))
}

fn shell_quote(value: &str) -> String {
    format!("'{}'", value.replace('\'', "'\\''"))
}

fn parse_kwin_meta(text: &str, key: &str) -> Option<i64> {
    let marker = format!("'{key}': <");
    let start = text.find(&marker)? + marker.len();
    let rest = &text[start..];
    let inside = rest.split('>').next()?;
    inside.split_whitespace().last()?.parse().ok()
}

fn capture_kwin_gdbus() -> Result<ScreenFrame, String> {
    if std::env::var_os("DBUS_SESSION_BUS_ADDRESS").is_none() {
        return Err("no session bus".into());
    }
    let path = temp_capture_dir().join(format!("ak820-kwin-{}.raw", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let quoted = shell_quote(&path.to_string_lossy());
    let command = format!(
        "timeout 3 gdbus call --session --dest org.kde.KWin --object-path /org/kde/KWin/ScreenShot2 --method org.kde.KWin.ScreenShot2.CaptureWorkspace \"{{'include-cursor': <false>, 'native-resolution': <false>}}\" 3 3>{quoted}"
    );
    let output = std::process::Command::new("/bin/sh")
        .arg("-c")
        .arg(command)
        .output()
        .map_err(|error| error.to_string())?;
    if !output.status.success() {
        let _ = std::fs::remove_file(&path);
        let detail = String::from_utf8_lossy(&output.stderr).trim().to_string();
        return Err(if detail.is_empty() {
            "gdbus capture failed".into()
        } else {
            detail
        });
    }
    let text = String::from_utf8_lossy(&output.stdout);
    let width = parse_kwin_meta(&text, "width").unwrap_or(0).max(0) as usize;
    let height = parse_kwin_meta(&text, "height").unwrap_or(0).max(0) as usize;
    let stride = parse_kwin_meta(&text, "stride").unwrap_or(0).max(0) as usize;
    let format = parse_kwin_meta(&text, "format").unwrap_or(16);
    let expected = stride.saturating_mul(height);
    // KWin writes the raw frame to the passed fd asynchronously; gdbus can
    // return before all bytes have landed in the file.
    let deadline = Instant::now() + Duration::from_millis(800);
    while expected > 0
        && std::fs::metadata(&path).map(|meta| meta.len()).unwrap_or(0) < expected as u64
        && Instant::now() < deadline
    {
        std::thread::sleep(Duration::from_millis(2));
    }
    let data = std::fs::read(&path);
    let _ = std::fs::remove_file(&path);
    let data = data.map_err(|error| error.to_string())?;
    if stride == 0 || height == 0 || data.is_empty() {
        return Err("empty screenshot".into());
    }
    let width = if width == 0 { stride / 4 } else { width };
    if expected > data.len() {
        return Err("truncated screenshot".into());
    }
    if !matches!(format, 13 | 4 | 5 | 6 | 16 | 17 | 18 | 19 | 20 | 21) {
        return Err(format!("unsupported QImage format {format}"));
    }
    Ok(ScreenFrame::Raw {
        width,
        height,
        stride,
        format,
        data,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn layout_loads_all_keys() {
        let layout = Layout::load().expect("embedded layout");
        assert_eq!(layout.keys.len(), 82);
        assert_eq!(layout.led_count, 116);
        assert!(layout.keys.iter().all(|key| key.slot < 128));
    }

    #[test]
    fn hex_roundtrip_and_short_form() {
        assert_eq!(
            parse_hex("#ff2d55"),
            Some(Rgb {
                r: 255,
                g: 45,
                b: 85
            })
        );
        assert_eq!(parse_hex("0f0"), Some(Rgb { r: 0, g: 255, b: 0 }));
        assert_eq!(parse_hex("#12345"), None);
        assert_eq!(
            Rgb {
                r: 0,
                g: 160,
                b: 255
            }
            .hex(),
            "#00a0ff"
        );
    }

    #[test]
    fn legacy_frame_has_nine_groups_and_clamps_to_247() {
        let leds = vec![Rgb::WHITE; 116];
        let reports = legacy_reports(&leds, 255);
        assert_eq!(reports.len(), 9 * 12);
        assert!(reports.iter().all(|report| report.len() == 17));
        assert_eq!(&reports[0][..5], &[0xff, 0x22, 0xaa, 0, 0xf7]);
        assert_eq!(reports[0][4], 247);
        assert!(reports[0][11..].iter().all(|byte| *byte == 0));
    }

    #[test]
    fn v2_frame_maps_keys_to_slots_and_scales() {
        let layout = Layout::load().expect("embedded layout");
        let mut leds = vec![Rgb::BLACK; layout.led_count];
        leds[0] = Rgb {
            r: 255,
            g: 128,
            b: 0,
        };
        let frame = slot_frame(&leds, &layout.keys, 255);
        assert_eq!(frame.len(), 384);
        let slot = layout.keys.iter().find(|key| key.led == 0).unwrap().slot as usize;
        assert_eq!(&frame[slot * 3..slot * 3 + 3], &[247, 127, 0]);
    }

    #[test]
    #[ignore = "needs a live Wayland/X11 session"]
    fn desktop_capture_smoke() {
        for _ in 0..5 {
            let frame = capture_desktop().expect("desktop capture");
            let _ = average_colour(&frame);
        }
    }

    #[test]
    fn average_colour_samples_raw_frame() {
        let rgba = [255u8, 0, 0, 255].repeat(16);
        let frame = ScreenFrame::Raw {
            width: 4,
            height: 4,
            stride: 16,
            format: 16,
            data: rgba,
        };
        assert_eq!(average_colour(&frame), Rgb { r: 255, g: 0, b: 0 });

        let bgra = [0u8, 0, 255, 255].repeat(16);
        let frame = ScreenFrame::Raw {
            width: 4,
            height: 4,
            stride: 16,
            format: 18,
            data: bgra,
        };
        assert_eq!(average_colour(&frame), Rgb { r: 255, g: 0, b: 0 });
    }

    #[test]
    fn parses_kwin_capture_metadata() {
        let text = "({'format': <uint32 16>, 'height': <uint32 1080>, 'scale': <1.0>, 'stride': <uint32 7680>, 'width': <uint32 1920>},)";
        assert_eq!(parse_kwin_meta(text, "format"), Some(16));
        assert_eq!(parse_kwin_meta(text, "width"), Some(1920));
        assert_eq!(parse_kwin_meta(text, "height"), Some(1080));
        assert_eq!(parse_kwin_meta(text, "stride"), Some(7680));
        assert_eq!(parse_kwin_meta(text, "missing"), None);
    }

    #[test]
    fn screen_blend_midpoint_is_gradual() {
        let from = Rgb { r: 0, g: 0, b: 255 };
        let to = Rgb { r: 255, g: 0, b: 0 };
        assert_eq!(
            blend_rgb(from, to, 0.5),
            Rgb {
                r: 128,
                g: 0,
                b: 128
            }
        );
        assert_eq!(blend_rgb(from, to, 0.0), from);
        assert_eq!(blend_rgb(from, to, 1.0), to);
    }

    #[test]
    fn firmware_modes_simulate_on_all_keys() {
        let layout = Layout::load().expect("embedded layout");
        let mut base = HashMap::new();
        for key in &layout.keys {
            base.insert(key.led, Rgb::WHITE);
        }
        let colour = Rgb {
            r: 255,
            g: 80,
            b: 20,
        };
        let mut sim = FirmwareSim::new(layout.keys.len());
        let normal = sim.render(
            "normal",
            1.2,
            &layout.keys,
            layout.led_count,
            colour,
            4,
            2,
            0,
            0,
            false,
            &base,
        );
        for key in &layout.keys {
            assert_eq!(normal[key.led as usize], colour);
        }
        let custom = sim.render(
            "custom",
            1.2,
            &layout.keys,
            layout.led_count,
            colour,
            4,
            2,
            0,
            0,
            false,
            &base,
        );
        for key in &layout.keys {
            assert_eq!(custom[key.led as usize], Rgb::WHITE);
        }
        let dim = sim.render(
            "normal",
            1.2,
            &layout.keys,
            layout.led_count,
            colour,
            0,
            2,
            0,
            0,
            false,
            &base,
        );
        assert!(dim.iter().any(|pixel| *pixel != Rgb::BLACK));
        assert!(dim.iter().all(|pixel| *pixel != colour));

        for mode in FIRMWARE_MODES {
            let mut sim = FirmwareSim::new(layout.keys.len());
            let mut any_lit = false;
            let mut last_frame = vec![Rgb::BLACK; layout.led_count];
            for step in 0..90 {
                let t = step as f32 / 30.0;
                if (mode == "reaction" || mode == "ripples" || mode == "traverse") && step == 30 {
                    sim.press_led(layout.keys[40].led, t, &layout.keys);
                }
                last_frame = sim.render(
                    mode,
                    t,
                    &layout.keys,
                    layout.led_count,
                    colour,
                    4,
                    2,
                    0,
                    0,
                    false,
                    &base,
                );
                any_lit |= last_frame.iter().any(|pixel| *pixel != Rgb::BLACK);
            }
            assert_eq!(last_frame.len(), layout.led_count);
            assert!(any_lit, "{mode} produced only black");
        }
    }

    #[test]
    fn reactive_firmware_modes_wait_for_a_press() {
        let layout = Layout::load().expect("embedded layout");
        let base = HashMap::new();
        let colour = Rgb { r: 255, g: 0, b: 0 };
        for mode in ["reaction", "ripples", "traverse"] {
            let mut sim = FirmwareSim::new(layout.keys.len());
            let idle = sim.render(
                mode,
                1.0,
                &layout.keys,
                layout.led_count,
                colour,
                4,
                2,
                0,
                0,
                false,
                &base,
            );
            assert!(idle.iter().all(|pixel| *pixel == Rgb::BLACK), "{mode} idle");
            sim.press_led(layout.keys[40].led, 1.0, &layout.keys);
            let lit = sim.render(
                mode,
                1.05,
                &layout.keys,
                layout.led_count,
                colour,
                4,
                2,
                0,
                0,
                false,
                &base,
            );
            assert!(lit.iter().any(|pixel| *pixel != Rgb::BLACK), "{mode} press");
        }
    }

    #[test]
    fn roll_is_vertical_rainbow() {
        let layout = Layout::load().expect("embedded layout");
        let base = HashMap::new();
        let colour = Rgb::WHITE;
        let mut sim = FirmwareSim::new(layout.keys.len());
        let frame = sim.render(
            "roll",
            0.5,
            &layout.keys,
            layout.led_count,
            colour,
            4,
            2,
            0,
            0,
            false,
            &base,
        );
        let top_a = layout.keys.iter().find(|key| key.label == "F1").unwrap();
        let top_b = layout.keys.iter().find(|key| key.label == "F2").unwrap();
        assert_eq!(frame[top_a.led as usize], frame[top_b.led as usize]);
        let bottom = layout.keys.iter().find(|key| key.label == "Ctrl").unwrap();
        assert_ne!(frame[top_a.led as usize], frame[bottom.led as usize]);
    }

    #[test]
    fn spectrum_is_a_uniform_rotating_rainbow() {
        let layout = Layout::load().expect("embedded layout");
        let base = HashMap::new();
        let render = |colour: Rgb, t: f32, direction: u8| {
            let mut sim = FirmwareSim::new(layout.keys.len());
            sim.render(
                "spectrum",
                t,
                &layout.keys,
                layout.led_count,
                colour,
                4,
                2,
                direction,
                0,
                false,
                &base,
            )
        };
        let red = Rgb { r: 255, g: 0, b: 0 };
        let blue = Rgb { r: 0, g: 0, b: 255 };
        let frame = render(Rgb::WHITE, 0.2, 0);
        let first = frame[layout.keys[0].led as usize];
        assert!(
            layout
                .keys
                .iter()
                .all(|key| frame[key.led as usize] == first)
        );
        assert_eq!(frame, render(Rgb::WHITE, 0.2, 0));
        assert_eq!(render(red, 0.2, 0), render(blue, 0.2, 0));
        assert_ne!(render(Rgb::WHITE, 0.2, 0), render(Rgb::WHITE, 0.3, 0));
        assert_ne!(
            render(Rgb::WHITE, 0.2, 0),
            render(Rgb::WHITE, 0.2, 1),
            "direction reverses the hue cycle"
        );
    }

    #[test]
    fn serpentine_is_a_single_colour_brightness_wave_or_rainbow() {
        let layout = Layout::load().expect("embedded layout");
        let base = HashMap::new();
        let colour = Rgb { r: 255, g: 0, b: 0 };
        let mut sim = FirmwareSim::new(layout.keys.len());
        let frame = sim.render(
            "serpentine",
            0.2,
            &layout.keys,
            layout.led_count,
            colour,
            4,
            2,
            0,
            0,
            false,
            &base,
        );
        let lit: Vec<Rgb> = layout
            .keys
            .iter()
            .map(|key| frame[key.led as usize])
            .filter(|pixel| *pixel != Rgb::BLACK)
            .collect();
        assert!(!lit.is_empty());
        assert!(lit.iter().all(|pixel| pixel.g == 0 && pixel.b == 0));
        assert!(lit.iter().any(|pixel| *pixel != lit[0]));

        let mut sim = FirmwareSim::new(layout.keys.len());
        let rainbow = sim.render(
            "serpentine",
            0.2,
            &layout.keys,
            layout.led_count,
            colour,
            4,
            2,
            0,
            0,
            true,
            &base,
        );
        let colours: std::collections::HashSet<(u8, u8, u8)> = layout
            .keys
            .iter()
            .map(|key| {
                let pixel = rainbow[key.led as usize];
                (pixel.r, pixel.g, pixel.b)
            })
            .collect();
        assert!(colours.len() > 8, "random serpentine uses the palette");
    }

    #[test]
    fn flowers_keys_follow_firmware_key_order() {
        let layout = Layout::load().expect("embedded layout");
        let base = HashMap::new();
        let render = |colour: Rgb| {
            let mut sim = FirmwareSim::new(layout.keys.len());
            sim.render(
                "flowers",
                0.2,
                &layout.keys,
                layout.led_count,
                colour,
                4,
                2,
                0,
                0,
                false,
                &base,
            )
        };
        let frame = render(Rgb::WHITE);
        assert_eq!(frame, render(Rgb { r: 255, g: 0, b: 0 }));
        let colours: std::collections::HashSet<(u8, u8, u8)> = layout
            .keys
            .iter()
            .map(|key| {
                let pixel = frame[key.led as usize];
                (pixel.r, pixel.g, pixel.b)
            })
            .collect();
        assert!(colours.len() > 10);
        let mut sim = FirmwareSim::new(layout.keys.len());
        let later = sim.render(
            "flowers",
            0.4,
            &layout.keys,
            layout.led_count,
            Rgb::WHITE,
            4,
            2,
            0,
            0,
            false,
            &base,
        );
        assert_ne!(frame, later);
    }

    #[test]
    fn speed_is_concentric_rainbow_rings() {
        let layout = Layout::load().expect("embedded layout");
        let base = HashMap::new();
        let render = |colour: Rgb, direction: u8| {
            let mut sim = FirmwareSim::new(layout.keys.len());
            sim.render(
                "speed",
                0.2,
                &layout.keys,
                layout.led_count,
                colour,
                4,
                2,
                direction,
                0,
                false,
                &base,
            )
        };
        let frame = render(Rgb::WHITE, 0);
        assert_eq!(frame, render(Rgb { r: 255, g: 0, b: 0 }, 0));
        let by_label = |label: &str| {
            let key = layout.keys.iter().find(|key| key.label == label).unwrap();
            frame[key.led as usize]
        };
        let u = by_label("U");
        let right = by_label("Right");
        let ring_one: Vec<Rgb> = ["I", "Y", "J", "7", "8", "H"]
            .iter()
            .map(|label| by_label(label))
            .collect();
        assert!(ring_one.iter().all(|pixel| *pixel == ring_one[0]));
        assert_ne!(u, ring_one[0], "U is the centre of the rings");
        assert_ne!(right, ring_one[0], "the outer ring differs from the centre");
        assert_ne!(render(Rgb::WHITE, 0), render(Rgb::WHITE, 1));
    }

    #[test]
    fn wave_is_a_moving_diagonal_fade() {
        let layout = Layout::load().expect("embedded layout");
        let base = HashMap::new();
        let colour = Rgb {
            r: 255,
            g: 255,
            b: 255,
        };
        let mut sim = FirmwareSim::new(layout.keys.len());
        let mut max_lit = 0usize;
        let mut changed = false;
        let mut previous: Option<Vec<Rgb>> = None;
        for step in 0..90 {
            let t = step as f32 / 30.0;
            let frame = sim.render(
                "wave",
                t,
                &layout.keys,
                layout.led_count,
                colour,
                4,
                2,
                0,
                0,
                false,
                &base,
            );
            if step == 0 {
                assert!(frame.iter().all(|pixel| *pixel == Rgb::BLACK));
            }
            let lit = frame.iter().filter(|pixel| **pixel != Rgb::BLACK).count();
            max_lit = max_lit.max(lit);
            assert!(
                frame
                    .iter()
                    .filter(|pixel| **pixel != Rgb::BLACK)
                    .all(|pixel| pixel.r == pixel.g && pixel.g == pixel.b)
            );
            if let Some(last) = &previous {
                changed |= *last != frame;
            }
            previous = Some(frame);
        }
        assert!(max_lit > 20, "the wave should reach many keys");
        assert!(changed, "the wave should move over time");
    }

    #[test]
    fn cartoon_runs_the_firmware_cycle() {
        let layout = Layout::load().expect("embedded layout");
        let base = HashMap::new();
        let colour = Rgb {
            r: 255,
            g: 255,
            b: 255,
        };
        let mut sim = FirmwareSim::new(layout.keys.len());
        let key = |label: &str| layout.keys.iter().find(|key| key.label == label).unwrap();
        let (esc, j, f9, ctrl) = (key("Esc"), key("J"), key("F9"), key("Ctrl"));
        let mut first_lit = HashMap::<&str, f32>::new();
        let mut changed = false;
        let mut previous: Option<Vec<Rgb>> = None;
        for step in 0..120 {
            let t = step as f32 / 30.0;
            let frame = sim.render(
                "cartoon",
                t,
                &layout.keys,
                layout.led_count,
                colour,
                4,
                2,
                0,
                0,
                false,
                &base,
            );
            for (name, key) in [("Esc", esc), ("J", j), ("F9", f9), ("Ctrl", ctrl)] {
                if !first_lit.contains_key(name) && frame[key.led as usize].luminance() > 10.0 {
                    first_lit.insert(name, t);
                }
            }
            if let Some(last) = &previous {
                changed |= *last != frame;
            }
            previous = Some(frame);
        }
        assert!(changed);
        let esc_t = first_lit.get("Esc").copied().expect("Esc lights early");
        let j_t = first_lit.get("J").copied().expect("centre lights later");
        let f9_t = first_lit.get("F9").copied().expect("wave sweeps the board");
        assert!(esc_t < j_t && j_t < f9_t);
    }

    #[test]
    fn rainbow_effect_is_deterministic_and_bounded() {
        let layout = Layout::load().expect("embedded layout");
        let base = HashMap::new();
        let a = appearing_effect("rainbow", 1.0, &base, layout.led_count, &layout.keys, 1.0);
        let b = appearing_effect("rainbow", 1.0, &base, layout.led_count, &layout.keys, 1.0);
        assert_eq!(a, b);
        assert_eq!(a.len(), layout.led_count);
    }
}
