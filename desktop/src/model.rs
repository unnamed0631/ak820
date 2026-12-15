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
        0x0C => Some(("Down to up", "Up to down")),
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

fn scale_rgb(colour: Rgb, factor: f32) -> Rgb {
    let scale = |value: u8| (value as f32 * factor).round().clamp(0.0, 255.0) as u8;
    Rgb {
        r: scale(colour.r),
        g: scale(colour.g),
        b: scale(colour.b),
    }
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

fn hash01(seed: u32) -> f32 {
    let mut x = seed.wrapping_add(0x9e37_79b9);
    x ^= x >> 16;
    x = x.wrapping_mul(0x7feb_352d);
    x ^= x >> 15;
    x = x.wrapping_mul(0x846c_a68b);
    x ^= x >> 16;
    (x & 0x00ff_ffff) as f32 / 16_777_215.0
}

fn firmware_hue(led: u16, formula: f32, random: bool) -> f32 {
    if random {
        hash01(led as u32 * 37 + 11) * 360.0
    } else {
        formula.rem_euclid(360.0)
    }
}

/// Approximate the keyboard's stored light effects for the on-screen preview.
/// This is a visual simulation only; Apply writes the real firmware settings.
#[allow(clippy::too_many_arguments)]
pub fn firmware_effect_leds(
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
    let brightness_factor = brightness.min(4) as f32 / 4.0;
    if brightness_factor <= 0.0 {
        return vec![Rgb::BLACK; led_count];
    }
    let speed_factor = match speed {
        0 => 0.35,
        1 => 0.65,
        2 => 1.0,
        3 => 1.5,
        _ => 2.2,
    };
    let time = t * speed_factor;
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
    let base_hue = hue_of(colour);
    let mut out = vec![Rgb::BLACK; led_count];
    for key in keys {
        let cx = (key.x + key.w / 2.0) / max_x;
        let cy = (key.y + key.h / 2.0) / max_y;
        let x = if direction == 0 { cx } else { 1.0 - cx };
        let y = cy;
        let led = key.led;
        let key_colour = if random {
            hsv_to_rgb(hash01(led as u32 * 37 + 11) * 360.0, 0.9, 1.0)
        } else {
            colour
        };
        let colour = match mode {
            "normal" => key_colour,
            "custom" => base.get(&led).copied().unwrap_or(Rgb::BLACK),
            "breath" => {
                let pulse = 0.2 + 0.8 * (0.5 + 0.5 * (time * 2.0).sin());
                scale_rgb(key_colour, pulse)
            }
            "spectrum" => hsv_to_rgb((x * 180.0 + y * 90.0 + time * 42.0) % 360.0, 0.9, 0.95),
            "wave" => {
                let value = 0.3
                    + 0.7
                        * (0.5 + 0.5 * ((x * 2.0 + y) * std::f32::consts::TAU - time * 2.0).sin());
                let hue = firmware_hue(led, x * 240.0 + time * 36.0 + base_hue * 0.2, random);
                hsv_to_rgb(hue, 0.95, value)
            }
            "roll" => {
                let value =
                    0.2 + 0.8 * (0.5 + 0.5 * (x * std::f32::consts::TAU * 2.0 - time * 3.0).sin());
                scale_rgb(key_colour, value)
            }
            "corrugated" => {
                let value = 0.22
                    + 0.78
                        * (0.5
                            + 0.5
                                * ((x * 4.0 + y * 2.0) * std::f32::consts::TAU - time * 2.4).sin());
                scale_rgb(key_colour, value)
            }
            "cloud" => {
                let cloud =
                    0.5 + 0.25 * ((x * 5.0 + time * 0.7).sin() + (y * 4.0 - time * 0.5).sin());
                let value = 0.25 + 0.75 * cloud.clamp(0.0, 1.0);
                let hue = firmware_hue(led, base_hue + x * 50.0 + y * 30.0 + time * 12.0, random);
                hsv_to_rgb(hue, 0.55, value)
            }
            "serpentine" => {
                let head = (time * 0.45).rem_euclid(1.4) - 0.2;
                let distance = (x + y * 0.25 - head).abs();
                let value = if distance < 0.16 {
                    1.0 - distance / 0.16 * 0.65
                } else {
                    0.08
                };
                let hue = firmware_hue(led, base_hue + head * 180.0 + y * 40.0, random);
                hsv_to_rgb(hue, 0.95, value)
            }
            "reaction" => {
                let period = 1.2;
                let phase = (time * 0.8 + hash01(led as u32 * 53 + 7) * period) % period;
                let value = if phase < 0.22 {
                    1.0 - phase / 0.22 * 0.75
                } else {
                    0.07
                };
                let hue = firmware_hue(led, base_hue + 20.0 + y * 60.0, random);
                hsv_to_rgb(hue, 0.85, value)
            }
            "ripples" => {
                let distance = ((x - 0.5).powi(2) + (y - 0.5).powi(2)).sqrt();
                let value = 0.2 + 0.8 * (0.5 + 0.5 * (distance * 18.0 - time * 4.0).sin());
                let hue = firmware_hue(led, base_hue + distance * 180.0 + time * 15.0, random);
                hsv_to_rgb(hue, 0.85, value)
            }
            "traverse" => {
                let head = (time * 0.35).rem_euclid(1.3) - 0.15;
                let distance = (x - head).abs();
                let value = if distance < 0.12 {
                    1.0 - distance / 0.12 * 0.55
                } else {
                    0.07
                };
                scale_rgb(key_colour, value)
            }
            "stars" => {
                let phase = (time * 0.55 + hash01(led as u32 * 71 + 3)) % 1.0;
                let value = if phase > 0.82 {
                    (phase - 0.82) / 0.18
                } else {
                    0.04
                };
                let hue = firmware_hue(led, base_hue + 20.0, random);
                hsv_to_rgb(hue, 0.55, value)
            }
            "flowers" => {
                let angle = (y - 0.5).atan2(x - 0.5);
                let distance = ((x - 0.5).powi(2) + (y - 0.5).powi(2)).sqrt();
                let bloom = 0.5 + 0.5 * (angle * 6.0 + time * 1.5).sin();
                let wave = 0.5 + 0.5 * (distance * 12.0 - time * 2.0).sin();
                let value = (0.2 + 0.8 * wave * (0.55 + 0.45 * bloom)).clamp(0.0, 1.0);
                let hue = firmware_hue(led, base_hue + angle.to_degrees() + time * 18.0, random);
                hsv_to_rgb(hue, 0.85, value)
            }
            "cartoon" => {
                let cell = (x * 4.0).floor() as i32 + (y * 3.0).floor() as i32;
                let flow = (time * 0.8).floor() as i32;
                let hue = ((cell + flow) * 60).rem_euclid(360) as f32;
                hsv_to_rgb(firmware_hue(led, hue, random), 0.85, 1.0)
            }
            "rain" => {
                let column = (x * 8.0).floor() as u32;
                let column_hash = hash01(column * 29 + 5);
                let phase = (time * (0.55 + column_hash * 0.75) + column_hash * 7.0) % 1.0;
                let distance = (y - phase).abs();
                let value = (1.0 - distance / 0.16).max(0.0) * (0.45 + 0.55 * column_hash);
                let hue = firmware_hue(led, 190.0 + 50.0 * column_hash, random);
                hsv_to_rgb(hue, 0.75, value)
            }
            "scan" => {
                let head = (time * 0.5).rem_euclid(1.2) - 0.1;
                let distance = (x - head).abs();
                let value = (1.0 - distance / 0.18).max(0.0);
                let hue = firmware_hue(led, 200.0 + 60.0 * value, random);
                hsv_to_rgb(hue, 0.9, value)
            }
            "surmount" => {
                let value = match variant.min(3) {
                    0 => {
                        0.25 + 0.75
                            * (0.5 + 0.5 * (x * std::f32::consts::TAU * 4.0 - time * 2.5).sin())
                    }
                    1 => {
                        if ((x * 6.0 + time * 0.4).floor() as i32) % 2 == 0 {
                            1.0
                        } else {
                            0.16
                        }
                    }
                    2 => {
                        let cell = (x * 4.0).floor() as i32
                            + (y * 4.0).floor() as i32
                            + (time * 1.5).floor() as i32;
                        if cell % 2 == 0 { 1.0 } else { 0.22 }
                    }
                    _ => {
                        0.25 + 0.75
                            * (0.5
                                + 0.5 * ((x + y) * 3.0 * std::f32::consts::TAU - time * 3.0).sin())
                    }
                };
                let hue = firmware_hue(led, base_hue + x * 120.0 + y * 60.0, random);
                hsv_to_rgb(hue, 0.85, value)
            }
            "speed" => {
                let head = (time * 0.6).rem_euclid(1.3) - 0.15;
                let distance = (x * 0.75 + y * 0.25 - head).abs();
                let value = (1.0 - distance / 0.14).max(0.0);
                scale_rgb(key_colour, 0.12 + 0.88 * value)
            }
            _ => key_colour,
        };
        let colour = scale_rgb(colour, brightness_factor);
        if (led as usize) < out.len() {
            out[led as usize] = colour;
        }
    }
    out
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
        let normal = firmware_effect_leds(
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
        assert_eq!(normal.len(), layout.led_count);
        for key in &layout.keys {
            assert_eq!(normal[key.led as usize], colour);
        }
        let custom = firmware_effect_leds(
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
        for mode in FIRMWARE_MODES {
            let frame = firmware_effect_leds(
                mode,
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
            assert_eq!(frame.len(), layout.led_count);
            assert!(
                frame.iter().any(|pixel| *pixel != Rgb::BLACK),
                "{mode} produced only black"
            );
        }
        let dim = firmware_effect_leds(
            "normal",
            0.0,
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
        assert!(dim.iter().all(|pixel| *pixel == Rgb::BLACK));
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
