use crate::hid::{Device, DeviceInfo, FirmwareFields, scan_candidates};
use crate::model::{Layout, Rgb, ScreenSampler, appearing_effect, parse_hex};
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::mpsc::{self, Receiver, RecvTimeoutError, Sender};
use std::thread;
use std::time::{Duration, Instant};

#[derive(Clone, Debug)]
pub struct Lighting {
    pub effect: String,
    pub speed: f32,
    pub brightness: u8,
    pub fps: u8,
    pub screen_interval: f32,
    pub base: Vec<Rgb>,
}

impl Lighting {
    fn base_map(&self) -> HashMap<u16, Rgb> {
        self.base
            .iter()
            .enumerate()
            .map(|(index, colour)| (index as u16, *colour))
            .collect()
    }
}

pub enum Command {
    Refresh,
    SendOnce,
    Store,
    StartStream,
    StopStream,
    ApplyFirmware(FirmwareFields),
    UpdateLighting(Lighting),
    SaveProfile(Vec<(u16, Rgb)>),
    LoadProfile,
    Shutdown,
}

pub enum WorkerEvent {
    Device(Option<DeviceInfo>),
    Streaming(bool),
    Log(String),
    Screen(Rgb),
    Profile(HashMap<u16, Rgb>),
}

pub fn spawn(layout: Layout, lighting: Lighting) -> (Sender<Command>, Receiver<WorkerEvent>) {
    let (command_tx, command_rx) = mpsc::channel();
    let (event_tx, event_rx) = mpsc::channel();
    thread::Builder::new()
        .name("ak820-worker".into())
        .spawn(move || worker_loop(command_rx, event_tx, layout, lighting))
        .expect("spawn worker");
    (command_tx, event_rx)
}

fn profile_path() -> PathBuf {
    let home = std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_default();
    home.join(".config").join("ak820").join("profile.json")
}

fn send_log(tx: &Sender<WorkerEvent>, started: Instant, message: impl Into<String>) {
    let message = message.into();
    let line = format!("{:>6.1}s  {message}", started.elapsed().as_secs_f32());
    let _ = tx.send(WorkerEvent::Log(line));
}

fn open_first_device(
    layout: &Layout,
    event_tx: &Sender<WorkerEvent>,
    started: Instant,
) -> Option<(DeviceInfo, Device)> {
    let candidates = scan_candidates();
    if candidates.is_empty() {
        send_log(
            event_tx,
            started,
            "no AK820 detected; connect it and press Refresh",
        );
        let _ = event_tx.send(WorkerEvent::Device(None));
        return None;
    }
    let mut errors = Vec::new();
    for info in &candidates {
        match Device::open(info) {
            Ok(device) => {
                send_log(
                    event_tx,
                    started,
                    format!(
                        "connected {} {} ({:04x}:{:04x}) at {}",
                        if info.name.is_empty() {
                            "AK820"
                        } else {
                            &info.name
                        },
                        info.kind.label(),
                        info.vid,
                        info.pid,
                        info.path
                    ),
                );
                let _ = event_tx.send(WorkerEvent::Device(Some(info.clone())));
                return Some((info.clone(), device));
            }
            Err(error) => errors.push(error),
        }
        let _ = layout;
    }
    for error in errors {
        send_log(event_tx, started, error);
    }
    send_log(
        event_tx,
        started,
        "device found but could not be opened; see linux/60-ak820.rules",
    );
    let _ = event_tx.send(WorkerEvent::Device(None));
    None
}

fn current_leds(lighting: &Lighting, layout: &Layout, t: f32, screen_colour: Rgb) -> Vec<Rgb> {
    if lighting.effect == "screen" {
        return vec![screen_colour; layout.led_count];
    }
    let base = lighting.base_map();
    appearing_effect(
        &lighting.effect,
        t,
        &base,
        layout.led_count,
        &layout.keys,
        lighting.speed,
    )
}

fn worker_loop(
    command_rx: Receiver<Command>,
    event_tx: Sender<WorkerEvent>,
    layout: Layout,
    mut lighting: Lighting,
) {
    let started = Instant::now();
    let mut device = open_first_device(&layout, &event_tx, started);
    let mut streaming = false;
    let mut stream_started = Instant::now();
    let mut sampler = ScreenSampler::new();
    let mut screen_colour = Rgb::BLACK;

    loop {
        let message = if streaming {
            let wait_ms = (1000 / lighting.fps.max(1) as u64).max(10);
            match command_rx.recv_timeout(Duration::from_millis(wait_ms)) {
                Ok(command) => Some(command),
                Err(RecvTimeoutError::Timeout) => None,
                Err(RecvTimeoutError::Disconnected) => break,
            }
        } else if lighting.effect == "screen" {
            match command_rx.recv_timeout(Duration::from_millis(50)) {
                Ok(command) => Some(command),
                Err(RecvTimeoutError::Timeout) => None,
                Err(RecvTimeoutError::Disconnected) => break,
            }
        } else {
            match command_rx.recv() {
                Ok(command) => Some(command),
                Err(_) => break,
            }
        };

        if let Some(command) = message {
            match command {
                Command::Refresh => {
                    if streaming {
                        if let Some((_, backend)) = device.as_mut() {
                            let _ = backend.end_stream();
                        }
                        streaming = false;
                        let _ = event_tx.send(WorkerEvent::Streaming(false));
                    }
                    device = open_first_device(&layout, &event_tx, started);
                    sampler.reset_timer();
                }
                Command::UpdateLighting(next) => {
                    let was_screen = lighting.effect == "screen";
                    let effect_changed = lighting.effect != next.effect;
                    lighting = next;
                    if effect_changed && (was_screen || lighting.effect == "screen") {
                        sampler.reset_timer();
                    }
                }
                Command::SendOnce => {
                    let Some((_, backend)) = device.as_mut() else {
                        send_log(&event_tx, started, "connect an AK820 first");
                        continue;
                    };
                    let leds = current_leds(&lighting, &layout, 0.0, screen_colour);
                    match backend.send_frame(&leds, &layout.keys, lighting.brightness) {
                        Ok(()) => send_log(&event_tx, started, "sent one frame"),
                        Err(error) => {
                            send_log(&event_tx, started, format!("send failed: {error}"));
                        }
                    }
                }
                Command::Store => {
                    let Some((_, backend)) = device.as_mut() else {
                        send_log(&event_tx, started, "connect an AK820 first");
                        continue;
                    };
                    match backend.store_custom(&lighting.base, &layout.keys) {
                        Ok(()) => send_log(
                            &event_tx,
                            started,
                            "stored per-key colours (custom mode, area 0) and verified readback",
                        ),
                        Err(error) => {
                            send_log(&event_tx, started, format!("store failed: {error}"));
                        }
                    }
                }
                Command::StartStream => {
                    if device.is_none() {
                        send_log(&event_tx, started, "connect an AK820 first");
                        continue;
                    }
                    if streaming {
                        continue;
                    }
                    streaming = true;
                    stream_started = Instant::now();
                    let _ = event_tx.send(WorkerEvent::Streaming(true));
                    send_log(
                        &event_tx,
                        started,
                        format!("live streaming started at {} fps", lighting.fps),
                    );
                }
                Command::StopStream => {
                    if streaming {
                        streaming = false;
                        if let Some((_, backend)) = device.as_mut() {
                            if backend.kind() == crate::hid::DeviceKind::V2 {
                                if let Err(error) = backend.end_stream() {
                                    send_log(
                                        &event_tx,
                                        started,
                                        format!("stream stop failed: {error}"),
                                    );
                                }
                            }
                        }
                        let _ = event_tx.send(WorkerEvent::Streaming(false));
                        send_log(&event_tx, started, "live streaming stopped");
                    }
                }
                Command::ApplyFirmware(fields) => {
                    let Some((_, backend)) = device.as_mut() else {
                        send_log(&event_tx, started, "connect an AK820 first");
                        continue;
                    };
                    match backend.set_effect(&fields) {
                        Ok(message) => send_log(&event_tx, started, message),
                        Err(error) => {
                            send_log(
                                &event_tx,
                                started,
                                format!("firmware effect failed: {error}"),
                            );
                        }
                    }
                }
                Command::SaveProfile(colors) => {
                    let mut map = serde_json::Map::new();
                    for (led, colour) in colors {
                        map.insert(led.to_string(), serde_json::Value::String(colour.hex()));
                    }
                    let document = serde_json::json!({ "model": "ak820", "colors": map });
                    let path = profile_path();
                    let result = path
                        .parent()
                        .map(|parent| std::fs::create_dir_all(parent))
                        .unwrap_or(Ok(()))
                        .and_then(|_| {
                            std::fs::write(
                                &path,
                                serde_json::to_string_pretty(&document).unwrap_or_default(),
                            )
                        });
                    match result {
                        Ok(()) => send_log(
                            &event_tx,
                            started,
                            format!("profile saved to {}", path.display()),
                        ),
                        Err(error) => {
                            send_log(&event_tx, started, format!("save failed: {error}"));
                        }
                    }
                }
                Command::LoadProfile => {
                    let path = profile_path();
                    match std::fs::read_to_string(&path) {
                        Ok(text) => match serde_json::from_str::<serde_json::Value>(&text) {
                            Ok(document) => {
                                let mut colors = HashMap::new();
                                if let Some(map) =
                                    document.get("colors").and_then(|v| v.as_object())
                                {
                                    for (led, value) in map {
                                        if let (Ok(led), Some(hex)) =
                                            (led.parse::<u16>(), value.as_str())
                                        {
                                            if let Some(colour) = parse_hex(hex) {
                                                colors.insert(led, colour);
                                            }
                                        }
                                    }
                                }
                                send_log(
                                    &event_tx,
                                    started,
                                    format!(
                                        "loaded profile {} ({} keys)",
                                        path.display(),
                                        colors.len()
                                    ),
                                );
                                let _ = event_tx.send(WorkerEvent::Profile(colors));
                            }
                            Err(error) => {
                                send_log(&event_tx, started, format!("invalid profile: {error}"));
                            }
                        },
                        Err(error) => {
                            send_log(
                                &event_tx,
                                started,
                                format!("load failed ({}): {error}", path.display()),
                            );
                        }
                    }
                }
                Command::Shutdown => {
                    if streaming {
                        if let Some((_, backend)) = device.as_mut() {
                            if backend.kind() == crate::hid::DeviceKind::V2 {
                                let _ = backend.end_stream();
                            }
                        }
                    }
                    break;
                }
            }
        }

        if lighting.effect == "screen" {
            let (colour, error) = sampler.frame(
                Instant::now(),
                Duration::from_secs_f32(lighting.screen_interval.clamp(0.1, 10.0)),
            );
            if colour != screen_colour {
                screen_colour = colour;
                let _ = event_tx.send(WorkerEvent::Screen(colour));
            }
            if let Some(error) = error {
                send_log(&event_tx, started, error);
            }
        }

        if streaming {
            let t = stream_started.elapsed().as_secs_f32();
            let leds = current_leds(&lighting, &layout, t, screen_colour);
            let Some((_, backend)) = device.as_mut() else {
                streaming = false;
                let _ = event_tx.send(WorkerEvent::Streaming(false));
                continue;
            };
            if let Err(error) = backend.send_frame(&leds, &layout.keys, lighting.brightness) {
                send_log(&event_tx, started, format!("stream stopped: {error}"));
                streaming = false;
                let _ = event_tx.send(WorkerEvent::Streaming(false));
                if backend.kind() == crate::hid::DeviceKind::V2 {
                    let _ = backend.end_stream();
                }
            }
        }
    }

    if streaming {
        if let Some((_, backend)) = device.as_mut() {
            if backend.kind() == crate::hid::DeviceKind::V2 {
                let _ = backend.end_stream();
            }
        }
    }
}
