#[cfg_attr(target_family = "wasm", no_main)]
mod hid;
mod model;
mod worker;

use gpui::prelude::*;
use gpui::{
    App, AppContext, Bounds, ClickEvent, Context, CursorStyle, Div, ElementId, FocusHandle,
    FontWeight, IntoElement, KeyDownEvent, MouseButton, MouseDownEvent, MouseMoveEvent,
    ParentElement, QuitMode, Render, Role, SharedString, Stateful, TaskExt, TitlebarOptions,
    Toggled, Window, WindowBounds, WindowOptions, div, px, rgb, size,
};
use gpui_platform::application;
use model::{
    FIRMWARE_MODES, FirmwareSim, KeyLayout, Layout, PALETTE, Rgb, appearing_effect,
    mode_direction_labels, mode_supports_variant, parse_hex,
};
use std::collections::{HashMap, HashSet};
use std::rc::Rc;
use std::sync::Mutex;
use std::sync::mpsc::Sender;
use std::time::{Duration, Instant};
use worker::{Command, Lighting, WorkerEvent};

static SHUTDOWN_TX: Mutex<Option<Sender<Command>>> = Mutex::new(None);

const BG: u32 = 0x0F1115;
const PANEL: u32 = 0x181B21;
const PANEL2: u32 = 0x222630;
const BORDER: u32 = 0x303641;
const BORDER_STRONG: u32 = 0x414958;
const TEXT: u32 = 0xF1F4F8;
const MUTED: u32 = 0xA3ADBE;
const ACCENT: u32 = 0xD92D20;
const ACCENT_HOVER: u32 = 0xB42318;
const CANVAS: u32 = 0x0E1014;
const FOCUS: u32 = 0xFF9B94;
const GOOD: u32 = 0x6EE7A8;
const BAD: u32 = 0xFF8A80;

fn gpui_color(colour: Rgb) -> gpui::Rgba {
    gpui::Rgba {
        r: colour.r as f32 / 255.0,
        g: colour.g as f32 / 255.0,
        b: colour.b as f32 / 255.0,
        a: 1.0,
    }
}

#[derive(Clone, Copy)]
enum ButtonKind {
    Default,
    Strong,
    Primary,
}

fn action_button(
    id: impl Into<ElementId>,
    label: impl Into<SharedString>,
    kind: ButtonKind,
    enabled: bool,
) -> Stateful<Div> {
    let label: SharedString = label.into();
    let (background, foreground, hover_background, border) = match kind {
        ButtonKind::Primary => (ACCENT, 0xFFFFFF, ACCENT_HOVER, ACCENT),
        ButtonKind::Strong => (TEXT, BG, 0xFFFFFF, TEXT),
        ButtonKind::Default => (PANEL2, TEXT, 0x2A2F3A, BORDER),
    };
    div()
        .id(id)
        .flex()
        .items_center()
        .justify_center()
        .h(px(36.))
        .px(px(12.))
        .rounded(px(6.))
        .border_1()
        .border_color(rgb(border))
        .bg(rgb(background))
        .text_color(rgb(foreground))
        .text_size(px(13.))
        .font_weight(
            if matches!(kind, ButtonKind::Primary | ButtonKind::Strong) {
                FontWeight::SEMIBOLD
            } else {
                FontWeight::NORMAL
            },
        )
        .role(Role::Button)
        .aria_label(label.clone())
        .focusable()
        .tab_stop(true)
        .focus(move |style| style.border_color(rgb(FOCUS)))
        .when(enabled, |element| {
            element
                .cursor_pointer()
                .hover(move |style| style.bg(rgb(hover_background)))
                .active(move |style| style.opacity(0.85))
        })
        .when(!enabled, |element| element.opacity(0.45))
        .child(label)
}

fn step_button(id: impl Into<ElementId>, label: &'static str) -> Stateful<Div> {
    div()
        .id(id)
        .flex()
        .items_center()
        .justify_center()
        .size(px(28.))
        .rounded(px(6.))
        .border_1()
        .border_color(rgb(BORDER))
        .bg(rgb(PANEL2))
        .text_color(rgb(TEXT))
        .text_size(px(14.))
        .role(Role::Button)
        .aria_label(label)
        .focusable()
        .tab_stop(true)
        .focus(|style| style.border_color(rgb(FOCUS)))
        .cursor_pointer()
        .hover(|style| style.bg(rgb(0x2A2F3A)))
        .active(|style| style.opacity(0.8))
        .child(label)
}

fn section_title(title: &'static str) -> Div {
    div()
        .text_size(px(14.))
        .font_weight(FontWeight::SEMIBOLD)
        .text_color(rgb(TEXT))
        .child(title)
}

fn muted(text: impl Into<SharedString>) -> Div {
    div()
        .text_size(px(12.))
        .text_color(rgb(MUTED))
        .child(text.into())
}

/// Make a button respond immediately on mouse press and on keyboard activation.
/// Handling mouse-down directly avoids focus/click-state glitches where a
/// Tab-focused button ignores mouse clicks.
fn on_press(
    element: Stateful<Div>,
    cx: &mut Context<Ak820App>,
    handler: impl Fn(&mut Ak820App, &mut Context<Ak820App>) + 'static,
) -> Stateful<Div> {
    let handler = Rc::new(handler);
    let mouse_handler = handler.clone();
    element
        .on_mouse_down(
            MouseButton::Left,
            cx.listener(move |this, _: &MouseDownEvent, _, cx| {
                mouse_handler(this, cx);
            }),
        )
        .on_click(cx.listener(move |this, event: &ClickEvent, _, cx| {
            if matches!(event, ClickEvent::Keyboard(_)) {
                handler(this, cx);
            }
        }))
}

fn section(inner: impl IntoElement, last: bool) -> Div {
    div()
        .flex()
        .flex_col()
        .gap(px(8.))
        .p(px(16.))
        .when(!last, |element| {
            element.border_b_1().border_color(rgb(BORDER))
        })
        .child(inner)
}

#[derive(Clone, Copy)]
enum Adjust {
    BrightnessDown,
    BrightnessUp,
    SpeedDown,
    SpeedUp,
    FpsDown,
    FpsUp,
    ScreenDown,
    ScreenUp,
    FwBrightnessDown,
    FwBrightnessUp,
    FwSpeedDown,
    FwSpeedUp,
    FwVariantDown,
    FwVariantUp,
    FwModePrev,
    FwModeNext,
}

#[derive(Clone, Copy)]
enum Toggle {
    AllKeys,
    FirmwareRandom,
    FirmwareDirection,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum PreviewSource {
    Software,
    Firmware,
}

struct Ak820App {
    layout: Layout,
    base: HashMap<u16, Rgb>,
    selected: HashSet<u16>,
    colour: Rgb,
    hex_input: String,
    hex_error: Option<&'static str>,
    hex_focus: FocusHandle,
    root_focus: FocusHandle,
    firmware_sim: FirmwareSim,
    all_keys: bool,
    preview_source: PreviewSource,
    effect: &'static str,
    speed: f32,
    brightness_pct: f32,
    fps: u8,
    screen_interval: f32,
    screen_colour: Rgb,
    fw_mode_idx: usize,
    fw_brightness: u8,
    fw_speed: u8,
    fw_variant: u8,
    fw_direction: u8,
    fw_random: bool,
    device: Option<hid::DeviceInfo>,
    streaming: bool,
    log: Vec<String>,
    painting: bool,
    started: Instant,
    command_tx: Sender<Command>,
}

impl Ak820App {
    fn new(window: &mut Window, cx: &mut Context<Self>) -> Self {
        let layout = Layout::load().unwrap_or_else(|error| {
            eprintln!("{error}");
            Layout {
                led_count: 116,
                canvas: model::Canvas {
                    width: 474.0,
                    height: 185.0,
                },
                keys: Vec::new(),
            }
        });
        let mut base = HashMap::new();
        for key in &layout.keys {
            base.insert(
                key.led,
                Rgb {
                    r: 235,
                    g: 240,
                    b: 255,
                },
            );
        }
        let colour = Rgb::WHITE;
        let hex_focus = cx.focus_handle();
        let root_focus = cx.focus_handle();
        window.focus(&root_focus, cx);
        let firmware_sim = FirmwareSim::new(layout.keys.len());
        let lighting = Lighting {
            effect: "static".into(),
            speed: 1.0,
            brightness: 153,
            fps: 15,
            screen_interval: 1.0,
            base: (0..layout.led_count as u16)
                .map(|led| base.get(&led).copied().unwrap_or(Rgb::BLACK))
                .collect(),
        };
        let (command_tx, event_rx) = worker::spawn(layout.clone(), lighting.clone());
        if let Ok(mut slot) = SHUTDOWN_TX.lock() {
            *slot = Some(command_tx.clone());
        }
        let app = Self {
            layout,
            base,
            selected: HashSet::new(),
            colour,
            hex_input: colour.hex(),
            hex_error: None,
            hex_focus,
            root_focus,
            firmware_sim,
            all_keys: false,
            preview_source: PreviewSource::Software,
            effect: "static",
            speed: 1.0,
            brightness_pct: 60.0,
            fps: 15,
            screen_interval: 1.0,
            screen_colour: Rgb::BLACK,
            fw_mode_idx: 5,
            fw_brightness: 3,
            fw_speed: 2,
            fw_variant: 0,
            fw_direction: 0,
            fw_random: false,
            device: None,
            streaming: false,
            log: Vec::new(),
            painting: false,
            started: Instant::now(),
            command_tx,
        };

        let rx = event_rx;
        cx.spawn(async move |this, cx| {
            loop {
                cx.background_executor()
                    .timer(Duration::from_millis(50))
                    .await;
                let failed = this
                    .update(cx, |app, cx| {
                        let mut got_event = false;
                        while let Ok(event) = rx.try_recv() {
                            app.handle_event(event);
                            got_event = true;
                        }
                        let firmware_animated = app.preview_source == PreviewSource::Firmware
                            && !matches!(
                                FIRMWARE_MODES[app.fw_mode_idx],
                                "normal" | "custom" | "surmount"
                            );
                        if got_event || app.streaming || firmware_animated || app.effect != "static"
                        {
                            cx.notify();
                        }
                    })
                    .is_err();
                if failed {
                    break;
                }
            }
        })
        .detach();

        app
    }

    fn handle_event(&mut self, event: WorkerEvent) {
        match event {
            WorkerEvent::Device(info) => {
                let v2 = info
                    .as_ref()
                    .map(|device| device.kind == hid::DeviceKind::V2)
                    .unwrap_or(false);
                self.device = info;
                if !v2 {
                    self.preview_source = PreviewSource::Software;
                    self.streaming = false;
                }
            }
            WorkerEvent::Streaming(active) => {
                self.streaming = active;
            }
            WorkerEvent::Log(line) => {
                self.log.push(line);
                if self.log.len() > 250 {
                    let drain = self.log.len() - 250;
                    self.log.drain(0..drain);
                }
            }
            WorkerEvent::Screen(colour) => {
                self.screen_colour = colour;
            }
            WorkerEvent::Profile(colors) => {
                self.base.clear();
                for key in &self.layout.keys {
                    self.base.insert(
                        key.led,
                        colors.get(&key.led).copied().unwrap_or(Rgb {
                            r: 235,
                            g: 240,
                            b: 255,
                        }),
                    );
                }
                for (led, colour) in colors {
                    if (led as usize) < self.layout.led_count {
                        self.base.insert(led, colour);
                    }
                }
                self.selected.clear();
                self.push_lighting();
            }
        }
    }

    fn snapshot_lighting(&self) -> Lighting {
        let brightness = ((self.brightness_pct / 100.0) * 255.0)
            .round()
            .clamp(0.0, 255.0) as u8;
        Lighting {
            effect: self.effect.to_string(),
            speed: self.speed,
            brightness,
            fps: self.fps.clamp(1, 30),
            screen_interval: self.screen_interval.clamp(0.1, 10.0),
            base: (0..self.layout.led_count as u16)
                .map(|led| self.base.get(&led).copied().unwrap_or(Rgb::BLACK))
                .collect(),
        }
    }

    fn push_lighting(&mut self) {
        let lighting = self.snapshot_lighting();
        let _ = self.command_tx.send(Command::UpdateLighting(lighting));
    }

    fn local_log(&mut self, message: impl Into<String>) {
        self.log.push(format!(
            "{:>6.1}s  {}",
            self.started.elapsed().as_secs_f32(),
            message.into()
        ));
        if self.log.len() > 250 {
            let drain = self.log.len() - 250;
            self.log.drain(0..drain);
        }
    }

    fn is_v2(&self) -> bool {
        self.device
            .as_ref()
            .map(|device| device.kind == hid::DeviceKind::V2)
            .unwrap_or(false)
    }

    fn selection_text(&self) -> String {
        if self.selected.len() == 1 {
            let led = *self.selected.iter().next().unwrap();
            if let Some(key) = self.layout.keys.iter().find(|key| key.led == led) {
                return format!(
                    "{} / LED {} / slot {}",
                    key.display_name(),
                    key.led,
                    key.slot
                );
            }
            return format!("LED {led}");
        }
        if self.selected.len() > 1 {
            format!("{} keys selected", self.selected.len())
        } else {
            "No key selected".to_string()
        }
    }

    fn set_colour(&mut self, colour: Rgb) {
        self.colour = colour;
        self.hex_input = colour.hex();
        self.hex_error = None;
    }

    fn on_hex_key(&mut self, event: &KeyDownEvent, window: &mut Window, cx: &mut Context<Self>) {
        let key = event.keystroke.key.as_str();
        if key == "backspace" {
            self.hex_input.pop();
            self.hex_error = None;
        } else if key == "enter" {
            if let Some(colour) = parse_hex(&self.hex_input) {
                self.set_colour(colour);
            } else {
                self.hex_error = Some("Use a 6-digit hex colour such as #ff2d55.");
            }
        } else if key == "escape" {
            self.set_colour(self.colour);
            window.blur(cx);
        } else if let Some(chars) = event.keystroke.key_char.as_deref() {
            for ch in chars.chars() {
                if (ch.is_ascii_hexdigit() || ch == '#') && self.hex_input.len() < 7 {
                    self.hex_input.push(ch);
                    self.hex_error = None;
                }
            }
            if let Some(colour) = parse_hex(&self.hex_input) {
                self.colour = colour;
            }
        }
        cx.notify();
    }

    fn paint_led(&mut self, led: u16) {
        if self.all_keys {
            for key in &self.layout.keys {
                self.base.insert(key.led, self.colour);
            }
        } else {
            self.base.insert(led, self.colour);
        }
        self.push_lighting();
    }

    fn select_only(&mut self, led: u16) {
        self.selected.clear();
        self.selected.insert(led);
    }

    fn toggle_selected(&mut self, led: u16) {
        if !self.selected.remove(&led) {
            self.selected.insert(led);
        }
    }

    fn trigger_firmware_press(&mut self, led: u16) {
        if self.preview_source == PreviewSource::Firmware {
            let t = self.started.elapsed().as_secs_f32();
            self.firmware_sim.press_led(led, t, &self.layout.keys);
        }
    }

    fn led_for_key(&self, key: &str) -> Option<u16> {
        let normalized = match key.to_ascii_lowercase().as_str() {
            "escape" => "Esc".to_string(),
            "backspace" => "BackSpace".to_string(),
            "capslock" => "CapsLock".to_string(),
            "pageup" => "PageUp".to_string(),
            "pagedown" => "PageDown".to_string(),
            "up" | "arrowup" => "Up".to_string(),
            "down" | "arrowdown" => "Down".to_string(),
            "left" | "arrowleft" => "Left".to_string(),
            "right" | "arrowright" => "Right".to_string(),
            "return" => "Enter".to_string(),
            "space" => "Space".to_string(),
            "delete" => "Delete".to_string(),
            "home" => "Home".to_string(),
            "end" => "End".to_string(),
            "tab" => "Tab".to_string(),
            "shift" => "Shift".to_string(),
            "ctrl" | "control" => "Ctrl".to_string(),
            "alt" | "option" => "Alt".to_string(),
            "meta" | "super" | "cmd" | "win" => "Win".to_string(),
            "backquote" => "`".to_string(),
            "minus" => "-".to_string(),
            "equal" => "+".to_string(),
            "bracketleft" => "[".to_string(),
            "bracketright" => "]".to_string(),
            "backslash" => "\\\\".to_string(),
            "semicolon" => ";".to_string(),
            "quote" => "'".to_string(),
            "comma" => ",".to_string(),
            "period" => ".".to_string(),
            "slash" => "/".to_string(),
            _ => {
                let upper = key.to_ascii_uppercase();
                if upper.len() == 1 && upper.chars().all(|c| c.is_ascii_alphanumeric()) {
                    upper
                } else if key.len() == 1 {
                    key.to_string()
                } else if upper.is_ascii()
                    && upper.starts_with('F')
                    && !upper[1..].is_empty()
                    && upper[1..].chars().all(|c| c.is_ascii_digit())
                {
                    upper
                } else {
                    return None;
                }
            }
        };
        let single_alphanumeric =
            normalized.len() == 1 && normalized.chars().all(|c| c.is_ascii_alphanumeric());
        self.layout
            .keys
            .iter()
            .find(|layout_key| {
                let label = layout_key.display_name();
                if single_alphanumeric {
                    label.eq_ignore_ascii_case(&normalized)
                } else {
                    label == normalized
                }
            })
            .map(|layout_key| layout_key.led)
    }

    fn on_root_key_down(
        &mut self,
        event: &KeyDownEvent,
        _window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        if event.keystroke.modifiers.control
            || event.keystroke.modifiers.alt
            || event.keystroke.modifiers.platform
        {
            return;
        }
        if self.preview_source == PreviewSource::Firmware {
            if let Some(led) = self.led_for_key(&event.keystroke.key) {
                self.trigger_firmware_press(led);
                cx.notify();
            }
        }
    }

    fn on_key_down(&mut self, led: u16, event: &MouseDownEvent, cx: &mut Context<Self>) {
        if event.button == MouseButton::Right {
            self.trigger_firmware_press(led);
            self.select_only(led);
            self.base.insert(led, Rgb::BLACK);
            self.push_lighting();
            cx.notify();
            return;
        }
        if event.button != MouseButton::Left {
            return;
        }
        self.trigger_firmware_press(led);
        if event.modifiers.shift || event.modifiers.control || event.modifiers.platform {
            self.toggle_selected(led);
        } else {
            self.painting = true;
            self.select_only(led);
            self.paint_led(led);
        }
        cx.notify();
    }

    fn on_key_move(&mut self, led: u16, event: &MouseMoveEvent, cx: &mut Context<Self>) {
        if !self.painting || !event.dragging() {
            return;
        }
        if !self.selected.contains(&led) {
            self.selected.insert(led);
            self.paint_led(led);
            cx.notify();
        }
    }

    fn on_key_click(&mut self, led: u16, event: &ClickEvent, cx: &mut Context<Self>) {
        if let ClickEvent::Keyboard(_) = event {
            self.trigger_firmware_press(led);
            self.select_only(led);
            self.paint_led(led);
            cx.notify();
        }
    }

    fn apply_colour(&mut self, cx: &mut Context<Self>) {
        let targets: Vec<u16> = if self.all_keys {
            self.layout.keys.iter().map(|key| key.led).collect()
        } else if !self.selected.is_empty() {
            self.selected.iter().copied().collect()
        } else {
            self.layout.keys.iter().map(|key| key.led).collect()
        };
        for led in &targets {
            self.base.insert(*led, self.colour);
        }
        self.push_lighting();
        self.local_log(format!(
            "painted {} key(s) {}",
            targets.len(),
            self.colour.hex()
        ));
        cx.notify();
    }

    fn blackout(&mut self, cx: &mut Context<Self>) {
        for key in &self.layout.keys {
            self.base.insert(key.led, Rgb::BLACK);
        }
        self.push_lighting();
        if self.is_v2() {
            let _ = self.command_tx.send(Command::Store);
        } else {
            let _ = self.command_tx.send(Command::SendOnce);
        }
        self.local_log("blackout sent");
        cx.notify();
    }

    fn set_effect(&mut self, effect: &'static str, cx: &mut Context<Self>) {
        self.preview_source = PreviewSource::Software;
        self.effect = effect;
        self.push_lighting();
        cx.notify();
    }

    fn adjust(&mut self, action: Adjust, cx: &mut Context<Self>) {
        match action {
            Adjust::BrightnessDown => self.brightness_pct = (self.brightness_pct - 5.0).max(0.0),
            Adjust::BrightnessUp => self.brightness_pct = (self.brightness_pct + 5.0).min(100.0),
            Adjust::SpeedDown => self.speed = ((self.speed - 0.1).max(0.2) * 10.0).round() / 10.0,
            Adjust::SpeedUp => self.speed = ((self.speed + 0.1).min(4.0) * 10.0).round() / 10.0,
            Adjust::FpsDown => self.fps = self.fps.saturating_sub(1).max(1),
            Adjust::FpsUp => self.fps = (self.fps + 1).min(30),
            Adjust::ScreenDown => {
                self.screen_interval = ((self.screen_interval - 0.1).max(0.1) * 10.0).round() / 10.0
            }
            Adjust::ScreenUp => {
                self.screen_interval =
                    ((self.screen_interval + 0.1).min(10.0) * 10.0).round() / 10.0
            }
            Adjust::FwBrightnessDown => self.fw_brightness = self.fw_brightness.saturating_sub(1),
            Adjust::FwBrightnessUp => self.fw_brightness = (self.fw_brightness + 1).min(4),
            Adjust::FwSpeedDown => self.fw_speed = self.fw_speed.saturating_sub(1),
            Adjust::FwSpeedUp => self.fw_speed = (self.fw_speed + 1).min(4),
            Adjust::FwVariantDown => self.fw_variant = self.fw_variant.saturating_sub(1),
            Adjust::FwVariantUp => self.fw_variant = (self.fw_variant + 1).min(3),
            Adjust::FwModePrev => {
                self.fw_mode_idx = if self.fw_mode_idx == 0 {
                    FIRMWARE_MODES.len() - 1
                } else {
                    self.fw_mode_idx - 1
                };
                self.fw_direction = 0;
            }
            Adjust::FwModeNext => {
                self.fw_mode_idx = (self.fw_mode_idx + 1) % FIRMWARE_MODES.len();
                self.fw_direction = 0;
            }
        }
        if matches!(
            action,
            Adjust::FwModePrev
                | Adjust::FwModeNext
                | Adjust::FwBrightnessDown
                | Adjust::FwBrightnessUp
                | Adjust::FwSpeedDown
                | Adjust::FwSpeedUp
                | Adjust::FwVariantDown
                | Adjust::FwVariantUp
        ) {
            self.preview_source = PreviewSource::Firmware;
        }
        match action {
            Adjust::BrightnessDown
            | Adjust::BrightnessUp
            | Adjust::SpeedDown
            | Adjust::SpeedUp
            | Adjust::FpsDown
            | Adjust::FpsUp
            | Adjust::ScreenDown
            | Adjust::ScreenUp => self.push_lighting(),
            _ => {}
        }
        cx.notify();
    }

    fn toggle(&mut self, action: Toggle, cx: &mut Context<Self>) {
        match action {
            Toggle::AllKeys => self.all_keys = !self.all_keys,
            Toggle::FirmwareRandom => {
                self.fw_random = !self.fw_random;
                self.preview_source = PreviewSource::Firmware;
            }
            Toggle::FirmwareDirection => {
                self.fw_direction = if self.fw_direction == 0 { 1 } else { 0 };
                self.preview_source = PreviewSource::Firmware;
            }
        }
        cx.notify();
    }

    fn apply_firmware(&mut self, cx: &mut Context<Self>) {
        self.preview_source = PreviewSource::Firmware;
        let mode = FIRMWARE_MODES[self.fw_mode_idx];
        let fields = hid::FirmwareFields {
            mode: mode.to_string(),
            brightness: self.fw_brightness,
            speed: self.fw_speed,
            direction: if mode_direction_labels(mode).is_some() {
                Some(self.fw_direction)
            } else {
                None
            },
            random: self.fw_random,
            color: self.colour,
            variant: if mode_supports_variant(mode) {
                Some(self.fw_variant)
            } else {
                None
            },
        };
        let _ = self.command_tx.send(Command::ApplyFirmware(fields));
        cx.notify();
    }

    fn stepper_row(
        &self,
        cx: &mut Context<Self>,
        id_base: &'static str,
        label: &'static str,
        value: String,
        down: Adjust,
        up: Adjust,
    ) -> Div {
        div()
            .flex()
            .items_center()
            .justify_between()
            .gap(px(8.))
            .child(div().text_size(px(12.)).text_color(rgb(MUTED)).child(label))
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap(px(6.))
                    .child(on_press(
                        step_button(format!("{id_base}-dec"), "−"),
                        cx,
                        move |this, cx| this.adjust(down, cx),
                    ))
                    .child(
                        div()
                            .min_w(px(48.))
                            .text_align(gpui::TextAlign::Center)
                            .font_family("JetBrains Mono")
                            .text_size(px(12.))
                            .text_color(rgb(TEXT))
                            .child(value),
                    )
                    .child(on_press(
                        step_button(format!("{id_base}-inc"), "+"),
                        cx,
                        move |this, cx| this.adjust(up, cx),
                    )),
            )
    }

    fn toggle_row(
        &self,
        cx: &mut Context<Self>,
        id: &'static str,
        label: &'static str,
        on: bool,
        action: Toggle,
    ) -> Stateful<Div> {
        let element = div()
            .id(id)
            .flex()
            .items_center()
            .gap(px(8.))
            .h(px(28.))
            .rounded(px(4.))
            .border_1()
            .border_color(rgb(PANEL))
            .role(Role::CheckBox)
            .aria_label(label)
            .aria_toggled(if on { Toggled::True } else { Toggled::False })
            .focusable()
            .tab_stop(true)
            .focus(|style| style.border_color(rgb(FOCUS)))
            .cursor_pointer()
            .child(
                div()
                    .flex()
                    .items_center()
                    .justify_center()
                    .size(px(18.))
                    .rounded(px(4.))
                    .border_1()
                    .border_color(if on { rgb(ACCENT) } else { rgb(BORDER_STRONG) })
                    .bg(if on { rgb(ACCENT) } else { rgb(PANEL2) })
                    .text_size(px(12.))
                    .text_color(rgb(0xFFFFFF))
                    .child(if on { "✓" } else { "" }),
            )
            .child(div().text_size(px(12.)).text_color(rgb(MUTED)).child(label));
        on_press(element, cx, move |this, cx| this.toggle(action, cx))
    }

    fn render_key(
        &self,
        key: &KeyLayout,
        colour: Rgb,
        scale: f32,
        cx: &mut Context<Self>,
    ) -> Stateful<Div> {
        let led = key.led;
        let selected = self.selected.contains(&led);
        let x = key.x * scale;
        let y = key.y * scale;
        let width = ((key.w - 2.0) * scale).max(8.0);
        let height = ((key.h - 2.0) * scale).max(8.0);
        let font_size = (8.0 * scale * 0.85).clamp(9.5, 12.0);
        let label = key.short_label();
        div()
            .id(("key", led as usize))
            .absolute()
            .left(px(x))
            .top(px(y))
            .w(px(width))
            .h(px(height))
            .flex()
            .items_center()
            .justify_center()
            .rounded(px(4.))
            .border_1()
            .border_color(if selected {
                rgb(0xFFFFFF)
            } else {
                rgb(0x0B0D12)
            })
            .bg(gpui_color(colour))
            .text_color(rgb(colour.label_color()))
            .text_size(px(font_size))
            .font_weight(FontWeight::SEMIBOLD)
            .overflow_hidden()
            .cursor_pointer()
            .role(Role::Button)
            .aria_label(format!(
                "{} key, LED {}, slot {}",
                key.display_name(),
                key.led,
                key.slot
            ))
            .aria_toggled(if selected {
                Toggled::True
            } else {
                Toggled::False
            })
            .focusable()
            .tab_stop(true)
            .focus(|style| style.border_color(rgb(0xFFFFFF)))
            .hover(|style| style.opacity(0.9))
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(move |this, event: &MouseDownEvent, _, cx| {
                    this.on_key_down(led, event, cx)
                }),
            )
            .on_mouse_down(
                MouseButton::Right,
                cx.listener(move |this, event: &MouseDownEvent, _, cx| {
                    this.on_key_down(led, event, cx)
                }),
            )
            .on_mouse_move(cx.listener(move |this, event: &MouseMoveEvent, _, cx| {
                this.on_key_move(led, event, cx)
            }))
            .on_click(
                cx.listener(move |this, event: &ClickEvent, _, cx| {
                    this.on_key_click(led, event, cx)
                }),
            )
            .child(label)
    }

    fn render_sidebar(&mut self, cx: &mut Context<Self>) -> Stateful<Div> {
        let v2 = self.is_v2();
        let mut sections: Vec<Div> = Vec::new();

        let connected = self.device.is_some();
        let status_label = if self.streaming {
            "Streaming"
        } else if connected {
            "Connected"
        } else {
            "Not connected"
        };
        let status_color = if connected || self.streaming {
            GOOD
        } else {
            MUTED
        };
        let device_lines = match &self.device {
            Some(device) => format!(
                "{} ({:04x}:{:04x}) at {}",
                device.kind.label(),
                device.vid,
                device.pid,
                device.path
            ),
            None => "No AK820 detected.".to_string(),
        };
        let mut device_section = div()
            .flex()
            .flex_col()
            .gap(px(8.))
            .child(section_title("Device"))
            .child(
                div()
                    .font_family("JetBrains Mono")
                    .text_size(px(12.))
                    .text_color(rgb(status_color))
                    .child(status_label),
            )
            .child(muted(device_lines))
            .child(on_press(
                action_button(
                    "refresh",
                    if connected {
                        "Rescan devices"
                    } else {
                        "Scan for keyboard"
                    },
                    if connected {
                        ButtonKind::Default
                    } else {
                        ButtonKind::Primary
                    },
                    true,
                ),
                cx,
                |this, _| {
                    let _ = this.command_tx.send(Command::Refresh);
                },
            ));
        if self.device.is_none() {
            device_section = device_section.child(muted(
                "If the AK820 is connected, install linux/60-ak820.rules and reload udev, then scan again.",
            ));
        }
        sections.push(device_section);

        let mut colour_section = div()
            .flex()
            .flex_col()
            .gap(px(8.))
            .child(section_title("Colour"))
            .child(muted("Hex colour"))
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap(px(8.))
                    .child(
                        div()
                            .size(px(38.))
                            .rounded(px(6.))
                            .border_1()
                            .border_color(rgb(BORDER_STRONG))
                            .bg(gpui_color(self.colour)),
                    )
                    .child(
                        div()
                            .id("hex-input")
                            .flex_1()
                            .h(px(38.))
                            .px(px(10.))
                            .flex()
                            .items_center()
                            .rounded(px(6.))
                            .border_1()
                            .border_color(if self.hex_error.is_some() {
                                rgb(BAD)
                            } else {
                                rgb(BORDER)
                            })
                            .bg(rgb(PANEL2))
                            .font_family("JetBrains Mono")
                            .text_size(px(13.))
                            .text_color(rgb(TEXT))
                            .track_focus(&self.hex_focus)
                            .focus(|style| style.border_color(rgb(FOCUS)))
                            .cursor(CursorStyle::IBeam)
                            .on_mouse_down(
                                MouseButton::Left,
                                cx.listener(|this, _: &MouseDownEvent, window, cx| {
                                    window.focus(&this.hex_focus, cx);
                                    cx.notify();
                                }),
                            )
                            .on_key_down(cx.listener(Self::on_hex_key))
                            .child(self.hex_input.clone()),
                    )
                    .child(on_press(
                        action_button("paint", "Paint", ButtonKind::Strong, true),
                        cx,
                        |this, cx| {
                            if let Some(colour) = parse_hex(&this.hex_input) {
                                this.set_colour(colour);
                                this.apply_colour(cx);
                            } else {
                                this.hex_error = Some("Use a 6-digit hex colour such as #ff2d55.");
                                cx.notify();
                            }
                        },
                    )),
            );
        if let Some(error) = self.hex_error {
            colour_section =
                colour_section.child(div().text_size(px(12.)).text_color(rgb(BAD)).child(error));
        }
        let mut swatches = Vec::new();
        for (index, colour) in PALETTE.iter().enumerate() {
            let colour = *colour;
            swatches.push(on_press(
                div()
                    .id(("swatch", index))
                    .size(px(34.))
                    .rounded(px(5.))
                    .border_1()
                    .border_color(if self.colour == colour {
                        rgb(0xFFFFFF)
                    } else {
                        rgb(0x3A404C)
                    })
                    .bg(gpui_color(colour))
                    .role(Role::Button)
                    .aria_label(format!("Use colour {}", colour.hex()))
                    .focusable()
                    .tab_stop(true)
                    .focus(|style| style.border_color(rgb(0xFFFFFF)))
                    .cursor_pointer()
                    .hover(|style| style.border_color(rgb(0xD8DEE8))),
                cx,
                move |this, cx| {
                    this.set_colour(colour);
                    cx.notify();
                },
            ));
        }
        colour_section = colour_section
            .child(div().flex().flex_wrap().gap(px(6.)).children(swatches))
            .child(self.toggle_row(
                cx,
                "all-keys",
                "Apply to all keys",
                self.all_keys,
                Toggle::AllKeys,
            ))
            .child(self.stepper_row(
                cx,
                "brightness",
                "Brightness",
                format!("{:.0}%", self.brightness_pct),
                Adjust::BrightnessDown,
                Adjust::BrightnessUp,
            ));
        sections.push(colour_section);

        let effect_labels: [(&str, &str); 7] = [
            ("static", "Static"),
            ("rainbow", "Rainbow"),
            ("wave", "Wave"),
            ("breathe", "Breathe"),
            ("scan", "Scan"),
            ("screen", "Screen"),
            ("off", "Off"),
        ];
        let effect_buttons: Vec<Stateful<Div>> = effect_labels
            .iter()
            .enumerate()
            .map(|(index, (value, label))| {
                let value = *value;
                let active = self.effect == value;
                on_press(
                    action_button(("effect", index), *label, ButtonKind::Default, true)
                        .h(px(30.))
                        .px(px(9.))
                        .text_size(px(12.))
                        .when(
                            active && self.preview_source == PreviewSource::Software,
                            |element| {
                                element
                                    .bg(rgb(ACCENT))
                                    .border_color(rgb(ACCENT))
                                    .text_color(rgb(0xFFFFFF))
                            },
                        )
                        .aria_toggled(
                            if active && self.preview_source == PreviewSource::Software {
                                Toggled::True
                            } else {
                                Toggled::False
                            },
                        ),
                    cx,
                    move |this, cx| this.set_effect(value, cx),
                )
            })
            .collect();
        let mut effect_section = div()
            .flex()
            .flex_col()
            .gap(px(8.))
            .child(section_title("Software effect"))
            .child(
                div()
                    .flex()
                    .flex_wrap()
                    .gap(px(6.))
                    .children(effect_buttons),
            )
            .child(self.stepper_row(
                cx,
                "effect-speed",
                "Speed",
                format!("{:.1}×", self.speed),
                Adjust::SpeedDown,
                Adjust::SpeedUp,
            ))
            .child(self.stepper_row(
                cx,
                "effect-fps",
                "FPS",
                self.fps.to_string(),
                Adjust::FpsDown,
                Adjust::FpsUp,
            ));
        if self.effect == "screen" {
            effect_section = effect_section.child(self.stepper_row(
                cx,
                "screen-interval",
                "Capture every",
                format!("{:.1}s", self.screen_interval),
                Adjust::ScreenDown,
                Adjust::ScreenUp,
            ));
        }
        sections.push(effect_section);

        let mode_name = FIRMWARE_MODES[self.fw_mode_idx];
        let mut firmware_section = div().flex().flex_col().gap(px(8.)).child(
            div()
                .flex()
                .items_center()
                .gap(px(6.))
                .child(section_title("Firmware effect"))
                .child(
                    div()
                        .px(px(5.))
                        .py(px(1.))
                        .rounded(px(4.))
                        .border_1()
                        .border_color(rgb(BORDER))
                        .bg(rgb(PANEL2))
                        .font_family("JetBrains Mono")
                        .text_size(px(11.))
                        .text_color(rgb(MUTED))
                        .child("V2"),
                ),
        );
        if v2 {
            let hint = if self.preview_source == PreviewSource::Firmware {
                "Showing this effect on the preview. Apply to store it on the keyboard."
            } else {
                "Stored on the keyboard and keeps running after the app closes."
            };
            firmware_section = firmware_section
                .child(muted(hint))
                .child(
                    div()
                        .flex()
                        .items_center()
                        .justify_between()
                        .gap(px(6.))
                        .child(muted("Mode"))
                        .child(
                            div()
                                .flex()
                                .items_center()
                                .gap(px(6.))
                                .child(on_press(
                                    step_button("fw-mode-prev", "‹"),
                                    cx,
                                    |this, cx| this.adjust(Adjust::FwModePrev, cx),
                                ))
                                .child(
                                    div()
                                        .min_w(px(96.))
                                        .text_align(gpui::TextAlign::Center)
                                        .text_size(px(12.))
                                        .text_color(rgb(TEXT))
                                        .child(mode_name.to_string()),
                                )
                                .child(on_press(
                                    step_button("fw-mode-next", "›"),
                                    cx,
                                    |this, cx| this.adjust(Adjust::FwModeNext, cx),
                                )),
                        ),
                )
                .child(self.stepper_row(
                    cx,
                    "fw-brightness",
                    "Brightness",
                    self.fw_brightness.to_string(),
                    Adjust::FwBrightnessDown,
                    Adjust::FwBrightnessUp,
                ))
                .child(self.stepper_row(
                    cx,
                    "fw-speed",
                    "Speed",
                    self.fw_speed.to_string(),
                    Adjust::FwSpeedDown,
                    Adjust::FwSpeedUp,
                ));
            if let Some((left, right)) = mode_direction_labels(mode_name) {
                firmware_section = firmware_section.child(self.toggle_row(
                    cx,
                    "fw-direction",
                    if self.fw_direction == 0 { left } else { right },
                    self.fw_direction != 0,
                    Toggle::FirmwareDirection,
                ));
            }
            if mode_supports_variant(mode_name) {
                firmware_section = firmware_section.child(self.stepper_row(
                    cx,
                    "fw-variant",
                    "Variant",
                    self.fw_variant.to_string(),
                    Adjust::FwVariantDown,
                    Adjust::FwVariantUp,
                ));
            }
            firmware_section = firmware_section
                .child(self.toggle_row(
                    cx,
                    "fw-random",
                    "Random colour",
                    self.fw_random,
                    Toggle::FirmwareRandom,
                ))
                .child(on_press(
                    action_button(
                        "apply-firmware",
                        "Apply firmware effect",
                        ButtonKind::Strong,
                        true,
                    ),
                    cx,
                    |this, cx| this.apply_firmware(cx),
                ));
        } else {
            firmware_section = firmware_section.child(muted(
                "Connect an EVision V2 keyboard to write firmware effects.",
            ));
        }
        sections.push(firmware_section);

        let actions_section = div()
            .flex()
            .flex_col()
            .gap(px(8.))
            .child(section_title("Actions"))
            .child(on_press(
                action_button("send-once", "Send one frame", ButtonKind::Strong, true),
                cx,
                |this, _| {
                    let _ = this.command_tx.send(Command::SendOnce);
                },
            ))
            .child(on_press(
                action_button(
                    "store",
                    "Store per-key colours (V2)",
                    ButtonKind::Default,
                    v2,
                ),
                cx,
                |this, _| {
                    if this.is_v2() {
                        let _ = this.command_tx.send(Command::Store);
                    }
                },
            ))
            .child(on_press(
                action_button(
                    "stream",
                    if self.streaming {
                        "Stop live streaming"
                    } else {
                        "Start live streaming"
                    },
                    ButtonKind::Default,
                    true,
                )
                .when(self.streaming, |element| {
                    element.border_color(rgb(ACCENT)).text_color(rgb(0xFFFFFF))
                }),
                cx,
                |this, _| {
                    let command = if this.streaming {
                        Command::StopStream
                    } else {
                        Command::StartStream
                    };
                    let _ = this.command_tx.send(command);
                },
            ))
            .child(
                div()
                    .flex()
                    .gap(px(6.))
                    .child(on_press(
                        action_button("blackout", "Blackout", ButtonKind::Default, true)
                            .flex_1()
                            .px(px(6.))
                            .text_size(px(12.)),
                        cx,
                        |this, cx| this.blackout(cx),
                    ))
                    .child(on_press(
                        action_button("save", "Save profile", ButtonKind::Default, true)
                            .flex_1()
                            .px(px(6.))
                            .text_size(px(12.)),
                        cx,
                        |this, _| {
                            let colors: Vec<(u16, Rgb)> = this
                                .layout
                                .keys
                                .iter()
                                .map(|key| {
                                    (
                                        key.led,
                                        this.base.get(&key.led).copied().unwrap_or(Rgb::BLACK),
                                    )
                                })
                                .collect();
                            let _ = this.command_tx.send(Command::SaveProfile(colors));
                        },
                    ))
                    .child(on_press(
                        action_button("load", "Load profile", ButtonKind::Default, true)
                            .flex_1()
                            .px(px(6.))
                            .text_size(px(12.)),
                        cx,
                        |this, _| {
                            let _ = this.command_tx.send(Command::LoadProfile);
                        },
                    )),
            );
        sections.push(actions_section);

        // Keep output actions visible without scrolling: Device, Colour, Actions,
        // Software effect, Firmware effect.
        let actions = sections.remove(4);
        sections.insert(2, actions);

        let last_index = sections.len().saturating_sub(1);
        div()
            .id("sidebar")
            .w(px(360.))
            .flex_none()
            .h_full()
            .overflow_y_scroll()
            .rounded(px(10.))
            .border_1()
            .border_color(rgb(BORDER))
            .bg(rgb(PANEL))
            .children(
                sections
                    .into_iter()
                    .enumerate()
                    .map(|(index, element)| section(element, index == last_index)),
            )
    }
}

impl Render for Ak820App {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let preview_time = self.started.elapsed().as_secs_f32();
        let preview_leds = match self.preview_source {
            PreviewSource::Firmware => self.firmware_sim.render(
                FIRMWARE_MODES[self.fw_mode_idx],
                preview_time,
                &self.layout.keys,
                self.layout.led_count,
                self.colour,
                self.fw_brightness,
                self.fw_speed,
                self.fw_direction,
                self.fw_variant,
                self.fw_random,
                &self.base,
            ),
            PreviewSource::Software => {
                if self.effect == "screen" {
                    vec![self.screen_colour; self.layout.led_count]
                } else {
                    appearing_effect(
                        self.effect,
                        preview_time,
                        &self.base,
                        self.layout.led_count,
                        &self.layout.keys,
                        self.speed,
                    )
                }
            }
        };

        let viewport_width = window.viewport_size().width.as_f32();
        let left_width = (viewport_width - 40.0 - 16.0 - 360.0).max(460.0);
        let stage_inner = (left_width - 84.0).max(300.0);
        let scale = (stage_inner / self.layout.canvas.width).clamp(0.8, 1.85);
        let canvas_width = self.layout.canvas.width * scale;
        let canvas_height = self.layout.canvas.height * scale;

        let mut key_elements = Vec::new();
        for key in &self.layout.keys {
            let colour = preview_leds
                .get(key.led as usize)
                .copied()
                .unwrap_or(Rgb::BLACK);
            key_elements.push(self.render_key(key, colour, scale, cx));
        }

        let keyboards_panel = div()
            .flex()
            .flex_col()
            .gap(px(12.))
            .p(px(16.))
            .rounded(px(10.))
            .border_1()
            .border_color(rgb(BORDER))
            .bg(rgb(PANEL))
            .child(
                div()
                    .flex()
                    .items_start()
                    .justify_between()
                    .gap(px(12.))
                    .child(
                        div()
                            .flex()
                            .flex_col()
                            .gap(px(2.))
                            .child(section_title("Live preview"))
                            .child(muted(format!(
                                "{} keys / {} legacy LEDs / 128 V2 slots",
                                self.layout.keys.len(),
                                self.layout.led_count
                            ))),
                    )
                    .child(
                        div()
                            .pt(px(3.))
                            .font_family("JetBrains Mono")
                            .text_size(px(12.))
                            .text_color(rgb(MUTED))
                            .child(self.selection_text()),
                    ),
            )
            .child(
                div()
                    .rounded(px(8.))
                    .border_1()
                    .border_color(rgb(BORDER))
                    .bg(rgb(CANVAS))
                    .p(px(16.))
                    .flex()
                    .items_center()
                    .justify_center()
                    .child(
                        div()
                            .relative()
                            .w(px(canvas_width))
                            .h(px(canvas_height))
                            .children(key_elements),
                    ),
            )
            .child(muted(
                "Click or drag to paint. Shift- or Ctrl-click adds keys to the selection; right-click erases a key.",
            ));

        let log_lines: Vec<&str> = self.log.iter().rev().take(12).map(String::as_str).collect();
        let log_text = if log_lines.is_empty() {
            "Ready. Connect an AK820 to begin.".to_string()
        } else {
            log_lines.join("\n")
        };
        let log_panel = div()
            .flex_1()
            .min_h(px(0.))
            .w_full()
            .min_w(px(0.))
            .flex()
            .flex_col()
            .gap(px(8.))
            .p(px(16.))
            .rounded(px(10.))
            .border_1()
            .border_color(rgb(BORDER))
            .bg(rgb(PANEL))
            .child(section_title("Log"))
            .child(
                div()
                    .id("log-scroll")
                    .flex_1()
                    .min_h(px(0.))
                    .w_full()
                    .min_w(px(0.))
                    .overflow_hidden()
                    .rounded(px(6.))
                    .border_1()
                    .border_color(rgb(BORDER))
                    .bg(rgb(CANVAS))
                    .p(px(10.))
                    .font_family("JetBrains Mono")
                    .text_size(px(11.))
                    .line_height(px(17.))
                    .text_color(rgb(MUTED))
                    .whitespace_normal()
                    .child(log_text),
            );

        let sidebar = self.render_sidebar(cx);

        let body = div()
            .flex()
            .gap(px(16.))
            .p(px(16.))
            .flex_1()
            .min_h(px(0.))
            .child(
                div()
                    .flex_1()
                    .min_w(px(0.))
                    .h_full()
                    .flex()
                    .flex_col()
                    .gap(px(16.))
                    .child(keyboards_panel)
                    .child(log_panel),
            )
            .child(sidebar);

        div()
            .id("root")
            .track_focus(&self.root_focus)
            .on_key_down(cx.listener(Self::on_root_key_down))
            .size_full()
            .flex()
            .flex_col()
            .bg(rgb(BG))
            .text_color(rgb(TEXT))
            .text_size(px(13.))
            .on_mouse_up(
                MouseButton::Left,
                cx.listener(|this, _: &gpui::MouseUpEvent, _, cx| {
                    if this.painting {
                        this.painting = false;
                        cx.notify();
                    }
                }),
            )
            .child(body)
    }
}

fn main() {
    application()
        .with_quit_mode(QuitMode::LastWindowClosed)
        .run(|cx: &mut App| {
            cx.on_window_closed(|cx, _| {
                if cx.windows().is_empty() {
                    if let Ok(mut slot) = SHUTDOWN_TX.lock() {
                        if let Some(tx) = slot.take() {
                            let _ = tx.send(Command::Shutdown);
                        }
                    }
                    std::thread::sleep(Duration::from_millis(100));
                    cx.quit();
                }
            })
            .detach();
            let bounds = Bounds::centered(None, size(px(1280.0), px(860.0)), cx);
            cx.open_window(
                WindowOptions {
                    window_bounds: Some(WindowBounds::Windowed(bounds)),
                    window_min_size: Some(size(px(1060.0), px(680.0))),
                    titlebar: Some(TitlebarOptions {
                        title: Some("AJAZZ AK820 Control".into()),
                        ..Default::default()
                    }),
                    app_id: Some("ajazz-ak820".into()),
                    ..Default::default()
                },
                |window, cx| cx.new(|cx| Ak820App::new(window, cx)),
            )
            .detach_and_log_err(cx);
            cx.activate(true);
        });
}
