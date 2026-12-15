use crate::model::{KeyLayout, Rgb, firmware_mode_id, legacy_reports, parse_hex, slot_frame};
use std::ffi::CString;
use std::fs;
use std::os::fd::RawFd;
use std::path::Path;
use std::time::{Duration, Instant};

const HIDIOCGRAWINFO: libc::c_ulong = 0x80084803;
const HIDIOCGRDESCSIZE: libc::c_ulong = 0x80044801;
const HIDIOCGRDESC: libc::c_ulong = 0x90044802;
const HID_MAX_DESCRIPTOR_SIZE: usize = 4096;

const V2_VID: u16 = 0x320F;
const V2_PID: u16 = 0x505B;
const V2_USAGE_PAGE: u16 = 0xFF1C;
const V2_USAGE: u16 = 0x92;
const V2_REPORT_ID: u8 = 0x04;
const V2_PACKET: usize = 64;
const V2_CHUNK: usize = 0x38;
const V2_MAP_SIZE: usize = 128;
const V2_CONFIG_LEN: usize = 0x1D;

const LEGACY_VID: u16 = 0x0C45;
const LEGACY_PID: u16 = 0x1007;

const CMD_BEGIN: u8 = 0x01;
const CMD_END: u8 = 0x02;
const CMD_READ_CAPS: u8 = 0x03;
const CMD_READ_CONFIG: u8 = 0x05;
const CMD_WRITE_CONFIG: u8 = 0x06;
const CMD_READ_KEYMAP: u8 = 0x07;
const CMD_READ_CUSTOM: u8 = 0x0A;
const CMD_WRITE_CUSTOM: u8 = 0x0B;
const CMD_DIRECT: u8 = 0x12;
const CMD_DIRECT_END: u8 = 0x13;
const CMD_READ_1B: u8 = 0x1B;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DeviceKind {
    V2,
    Legacy,
}

impl DeviceKind {
    pub fn label(self) -> &'static str {
        match self {
            DeviceKind::V2 => "EVision V2",
            DeviceKind::Legacy => "Legacy 17-byte",
        }
    }
}

#[derive(Clone, Debug)]
pub struct DeviceInfo {
    pub path: String,
    pub name: String,
    pub vid: u16,
    pub pid: u16,
    pub kind: DeviceKind,
}

#[derive(Clone, Debug)]
struct OutputReport {
    report_id: u8,
    total_bytes: usize,
    usage_page: u16,
    usage: Option<u16>,
}

#[derive(Clone, Debug)]
struct HidrawDevice {
    path: String,
    name: String,
    vid: u16,
    pid: u16,
    outputs: Vec<OutputReport>,
}

impl HidrawDevice {
    fn matches_v2(&self) -> bool {
        self.vid == V2_VID
            && self.pid == V2_PID
            && self.outputs.iter().any(|report| {
                report.usage_page == V2_USAGE_PAGE
                    && report.usage == Some(V2_USAGE)
                    && report.report_id == V2_REPORT_ID
                    && report.total_bytes == 64
            })
    }

    fn matches_legacy(&self) -> bool {
        self.vid == LEGACY_VID
            && self.pid == LEGACY_PID
            && self.outputs.iter().any(|report| report.total_bytes == 17)
    }

    fn kind(&self) -> Option<DeviceKind> {
        if self.matches_v2() {
            Some(DeviceKind::V2)
        } else if self.matches_legacy() {
            Some(DeviceKind::Legacy)
        } else {
            None
        }
    }

    fn info(&self, kind: DeviceKind) -> DeviceInfo {
        DeviceInfo {
            path: self.path.clone(),
            name: self.name.clone(),
            vid: self.vid,
            pid: self.pid,
            kind,
        }
    }
}

pub fn scan_candidates() -> Vec<DeviceInfo> {
    let mut devices = Vec::new();
    let Ok(entries) = fs::read_dir("/dev") else {
        return devices;
    };
    let mut paths: Vec<String> = entries
        .flatten()
        .filter_map(|entry| {
            let name = entry.file_name().to_string_lossy().to_string();
            if name.starts_with("hidraw") {
                Some(format!("/dev/{name}"))
            } else {
                None
            }
        })
        .collect();
    paths.sort();
    for path in paths {
        if let Ok(device) = inspect_device(&path) {
            if let Some(kind) = device.kind() {
                devices.push(device.info(kind));
            }
        }
    }
    devices.sort_by_key(|device| match device.kind {
        DeviceKind::V2 => 0,
        DeviceKind::Legacy => 1,
    });
    devices
}

fn inspect_device(path: &str) -> Result<HidrawDevice, String> {
    let (name, sys_vid, sys_pid) = sysfs_identity(path);
    let mut device = HidrawDevice {
        path: path.to_string(),
        name,
        vid: sys_vid,
        pid: sys_pid,
        outputs: Vec::new(),
    };
    match open_raw(path, libc::O_RDONLY | libc::O_NONBLOCK) {
        Ok(fd) => {
            let mut info = [0u8; 8];
            if unsafe { libc::ioctl(fd, HIDIOCGRAWINFO as _, info.as_mut_ptr()) } == 0 {
                let vendor = u16::from_ne_bytes([info[4], info[5]]);
                let product = u16::from_ne_bytes([info[6], info[7]]);
                if vendor != 0 {
                    device.vid = vendor;
                    device.pid = product;
                }
            }
            if let Ok(bytes) = read_descriptor(fd) {
                device.outputs = parse_report_descriptor(&bytes);
            }
            unsafe { libc::close(fd) };
        }
        Err(_) => {
            let node = Path::new(path)
                .file_name()
                .map(|name| name.to_string_lossy().to_string())
                .unwrap_or_default();
            let sysfs = format!("/sys/class/hidraw/{node}/device/report_descriptor");
            if let Ok(bytes) = fs::read(sysfs) {
                device.outputs = parse_report_descriptor(&bytes);
            }
        }
    }
    Ok(device)
}

fn sysfs_identity(path: &str) -> (String, u16, u16) {
    let node = Path::new(path)
        .file_name()
        .map(|name| name.to_string_lossy().to_string())
        .unwrap_or_default();
    let uevent = format!("/sys/class/hidraw/{node}/device/uevent");
    let mut name = String::new();
    let mut vid = 0u16;
    let mut pid = 0u16;
    if let Ok(text) = fs::read_to_string(uevent) {
        for line in text.lines() {
            if let Some(value) = line.strip_prefix("HID_NAME=") {
                name = value.to_string();
            } else if let Some(value) = line.strip_prefix("HID_ID=") {
                let parts: Vec<&str> = value.split(':').collect();
                if parts.len() == 3 {
                    vid = u16::from_str_radix(parts[1], 16).unwrap_or(0);
                    pid = u16::from_str_radix(parts[2], 16).unwrap_or(0);
                }
            }
        }
    }
    (name, vid, pid)
}

fn open_raw(path: &str, flags: libc::c_int) -> Result<RawFd, String> {
    let path_c = CString::new(path).map_err(|error| error.to_string())?;
    let fd = unsafe { libc::open(path_c.as_ptr(), flags) };
    if fd < 0 {
        Err(std::io::Error::last_os_error().to_string())
    } else {
        Ok(fd)
    }
}

fn read_descriptor(fd: RawFd) -> Result<Vec<u8>, String> {
    let mut size_buf = [0u8; 4];
    let rc = unsafe { libc::ioctl(fd, HIDIOCGRDESCSIZE as _, size_buf.as_mut_ptr()) };
    if rc < 0 {
        return Err(std::io::Error::last_os_error().to_string());
    }
    let size = u32::from_ne_bytes(size_buf) as usize;
    if size == 0 || size > HID_MAX_DESCRIPTOR_SIZE {
        return Err(format!("unexpected HID descriptor size {size}"));
    }
    let mut buf = vec![0u8; 4 + size];
    buf[0..4].copy_from_slice(&(size as u32).to_ne_bytes());
    let rc = unsafe { libc::ioctl(fd, HIDIOCGRDESC as _, buf.as_mut_ptr()) };
    if rc < 0 {
        return Err(std::io::Error::last_os_error().to_string());
    }
    let actual = u32::from_ne_bytes([buf[0], buf[1], buf[2], buf[3]]) as usize;
    let actual = actual.min(size);
    Ok(buf[4..4 + actual].to_vec())
}

fn parse_report_descriptor(desc: &[u8]) -> Vec<OutputReport> {
    let mut usage_page: u16 = 0;
    let mut report_size: u32 = 0;
    let mut report_count: u32 = 0;
    let mut report_id: u8 = 0;
    let mut stack: Vec<(u16, u32, u32, u8)> = Vec::new();
    let mut local_usages: Vec<(u16, Option<u16>)> = Vec::new();
    let mut collections: Vec<(u16, Option<u16>)> = Vec::new();
    let mut outputs = Vec::new();
    let mut index = 0usize;
    while index < desc.len() {
        let prefix = desc[index];
        index += 1;
        if prefix == 0xFE {
            if index + 2 > desc.len() {
                break;
            }
            let size = desc[index] as usize;
            index += 2 + size;
            continue;
        }
        let size = [0usize, 1, 2, 4][(prefix & 0x03) as usize];
        let item_type = (prefix >> 2) & 0x03;
        let tag = (prefix >> 4) & 0x0F;
        if index + size > desc.len() {
            break;
        }
        let mut value = 0u32;
        for offset in 0..size {
            value |= (desc[index + offset] as u32) << (8 * offset);
        }
        index += size;
        match item_type {
            1 => match tag {
                0x0 => usage_page = value as u16,
                0x7 => report_size = value,
                0x8 => report_id = value as u8,
                0x9 => report_count = value,
                0xA => stack.push((usage_page, report_size, report_count, report_id)),
                0xB => {
                    if let Some((page, size, count, id)) = stack.pop() {
                        usage_page = page;
                        report_size = size;
                        report_count = count;
                        report_id = id;
                    }
                }
                _ => {}
            },
            2 => {
                if tag == 0x0 {
                    local_usages.push((usage_page, Some(value as u16)));
                }
            }
            0 => {
                match tag {
                    0x9 => {
                        let bits = report_size * report_count;
                        let payload_bytes = bits.div_ceil(8) as usize;
                        let total_bytes = payload_bytes + if report_id != 0 { 1 } else { 0 };
                        let page = usage_page;
                        let (col_page, col_usage) =
                            collections.last().copied().unwrap_or((page, None));
                        let fallback = (page, if col_page == page { col_usage } else { None });
                        let usages = if local_usages.is_empty() {
                            vec![fallback]
                        } else {
                            local_usages.clone()
                        };
                        let mut seen = Vec::new();
                        for (usage_page, usage) in usages {
                            if seen.contains(&(usage_page, usage)) {
                                continue;
                            }
                            seen.push((usage_page, usage));
                            outputs.push(OutputReport {
                                report_id,
                                total_bytes,
                                usage_page,
                                usage,
                            });
                        }
                    }
                    0xA => {
                        if let Some(first) = local_usages.first() {
                            collections.push(*first);
                        } else {
                            collections.push((usage_page, None));
                        }
                    }
                    0xC => {
                        collections.pop();
                    }
                    _ => {}
                }
                local_usages.clear();
            }
            _ => {}
        }
    }
    outputs
}

#[derive(Debug)]
pub struct FirmwareFields {
    pub mode: String,
    pub brightness: u8,
    pub speed: u8,
    pub direction: Option<u8>,
    pub random: bool,
    pub color: Rgb,
    pub variant: Option<u8>,
}

pub enum Device {
    V2(V2Device),
    Legacy(LegacyDevice),
}

impl Device {
    pub fn open(info: &DeviceInfo) -> Result<Self, String> {
        match info.kind {
            DeviceKind::V2 => V2Device::open(&info.path).map(Device::V2),
            DeviceKind::Legacy => LegacyDevice::open(&info.path).map(Device::Legacy),
        }
    }

    pub fn kind(&self) -> DeviceKind {
        match self {
            Device::V2(_) => DeviceKind::V2,
            Device::Legacy(_) => DeviceKind::Legacy,
        }
    }

    pub fn send_frame(
        &mut self,
        leds: &[Rgb],
        keys: &[KeyLayout],
        brightness: u8,
    ) -> Result<(), String> {
        match self {
            Device::V2(device) => {
                let frame = slot_frame(leds, keys, brightness);
                device.stream_frame(&frame)
            }
            Device::Legacy(device) => {
                let reports = legacy_reports(leds, brightness);
                device.write_reports(&reports)
            }
        }
    }

    pub fn end_stream(&mut self) -> Result<(), String> {
        match self {
            Device::V2(device) => device.stream_end(),
            Device::Legacy(_) => Ok(()),
        }
    }

    pub fn store_custom(&mut self, leds: &[Rgb], keys: &[KeyLayout]) -> Result<(), String> {
        match self {
            Device::V2(device) => {
                let frame = slot_frame(leds, keys, 255);
                device.set_custom(&frame)
            }
            Device::Legacy(_) => Err(
                "Persistent per-key colours need the EVision V2 revision; send a frame instead."
                    .into(),
            ),
        }
    }

    pub fn set_effect(&mut self, fields: &FirmwareFields) -> Result<String, String> {
        match self {
            Device::V2(device) => device.set_effect(fields),
            Device::Legacy(_) => {
                Err("Firmware effects are only documented for the EVision V2 revision.".into())
            }
        }
    }
}

pub struct LegacyDevice {
    fd: RawFd,
}

impl LegacyDevice {
    fn open(path: &str) -> Result<Self, String> {
        let fd = open_device(path)?;
        Ok(Self { fd })
    }

    fn write_reports(&mut self, reports: &[Vec<u8>]) -> Result<(), String> {
        for report in reports {
            let mut offset = 0usize;
            while offset < report.len() {
                let written = unsafe {
                    libc::write(
                        self.fd,
                        report[offset..].as_ptr() as *const libc::c_void,
                        report.len() - offset,
                    )
                };
                if written <= 0 {
                    return Err(format!("write failed: {}", std::io::Error::last_os_error()));
                }
                offset += written as usize;
            }
        }
        Ok(())
    }
}

impl Drop for LegacyDevice {
    fn drop(&mut self) {
        unsafe { libc::close(self.fd) };
    }
}

pub struct V2Device {
    fd: RawFd,
}

impl V2Device {
    fn open(path: &str) -> Result<Self, String> {
        let fd = open_device(path)?;
        let flags = unsafe { libc::fcntl(fd, libc::F_GETFL) };
        if flags >= 0 {
            unsafe { libc::fcntl(fd, libc::F_SETFL, flags | libc::O_NONBLOCK) };
        }
        Ok(Self { fd })
    }

    fn drain(&self) {
        for _ in 0..256 {
            let mut pollfd = libc::pollfd {
                fd: self.fd,
                events: libc::POLLIN,
                revents: 0,
            };
            let ready = unsafe { libc::poll(&mut pollfd, 1, 0) };
            if ready <= 0 {
                return;
            }
            let mut buf = [0u8; 256];
            let n =
                unsafe { libc::read(self.fd, buf.as_mut_ptr() as *mut libc::c_void, buf.len()) };
            if n <= 0 {
                return;
            }
        }
    }

    fn read_echo(&self, packet: &[u8], timeout_ms: u64) -> Result<Option<Vec<u8>>, String> {
        let deadline = Instant::now() + Duration::from_millis(timeout_ms);
        while Instant::now() < deadline {
            let remaining = deadline
                .saturating_duration_since(Instant::now())
                .as_millis()
                .min(i32::MAX as u128) as i32;
            let mut pollfd = libc::pollfd {
                fd: self.fd,
                events: libc::POLLIN,
                revents: 0,
            };
            let ready = unsafe { libc::poll(&mut pollfd, 1, remaining.max(1)) };
            if ready <= 0 {
                break;
            }
            let mut raw = [0u8; 256];
            let n =
                unsafe { libc::read(self.fd, raw.as_mut_ptr() as *mut libc::c_void, raw.len()) };
            if n < 0 {
                let error = std::io::Error::last_os_error();
                if error.kind() == std::io::ErrorKind::WouldBlock {
                    continue;
                }
                return Err(format!("read failed: {error}"));
            }
            if n < 8 {
                continue;
            }
            let mut response = vec![0u8; V2_PACKET];
            let copied = (n as usize).min(V2_PACKET);
            response[..copied].copy_from_slice(&raw[..copied]);
            if response[0] != V2_REPORT_ID {
                continue;
            }
            if response[1..4] != packet[1..4] || response[5..7] != packet[5..7] {
                continue;
            }
            if response[7] != 0 {
                return Err(format!(
                    "device status 0x{:02x} for cmd 0x{:02x}",
                    response[7], packet[3]
                ));
            }
            return Ok(Some(response));
        }
        Ok(None)
    }

    fn query(
        &self,
        cmd: u8,
        length: usize,
        offset: usize,
        data: &[u8],
        timeout_ms: u64,
        retries: usize,
    ) -> Result<Vec<u8>, String> {
        if data.len() > V2_CHUNK {
            return Err("data too long for one packet".into());
        }
        if !command_allowed(cmd) {
            return Err(format!("command 0x{cmd:02x} is not on the allow-list"));
        }
        let end = offset + length.max(data.len());
        if !range_allowed(cmd, offset, end) {
            return Err(format!(
                "cmd 0x{cmd:02x} at 0x{offset:x}+{length} is outside the documented range"
            ));
        }
        let mut packet = [0u8; V2_PACKET];
        packet[0] = V2_REPORT_ID;
        packet[3] = cmd;
        packet[4] = length as u8;
        packet[5] = offset as u8;
        packet[6] = (offset >> 8) as u8;
        packet[8..8 + data.len()].copy_from_slice(data);
        let checksum: u32 = packet[3..V2_PACKET].iter().map(|byte| *byte as u32).sum();
        packet[1] = (checksum & 0xFF) as u8;
        packet[2] = ((checksum >> 8) & 0xFF) as u8;
        for _ in 0..=retries {
            self.drain();
            let written =
                unsafe { libc::write(self.fd, packet.as_ptr() as *const libc::c_void, V2_PACKET) };
            if written < 0 {
                return Err(format!("write failed: {}", std::io::Error::last_os_error()));
            }
            if written as usize != V2_PACKET {
                return Err(format!("short write {written}/{V2_PACKET}"));
            }
            if let Some(response) = self.read_echo(&packet, timeout_ms)? {
                return Ok(response);
            }
        }
        Err(format!("no reply to cmd 0x{cmd:02x}"))
    }

    fn read_block(&self, cmd: u8, total: usize, offset: usize) -> Result<Vec<u8>, String> {
        let mut out = Vec::with_capacity(total);
        while out.len() < total {
            let n = V2_CHUNK.min(total - out.len());
            let response = self.query(cmd, n, offset + out.len(), &[], 500, 2)?;
            out.extend_from_slice(&response[8..8 + n]);
        }
        Ok(out)
    }

    fn write_block(&self, cmd: u8, data: &[u8], offset: usize) -> Result<(), String> {
        for (index, chunk) in data.chunks(V2_CHUNK).enumerate() {
            let start = index * V2_CHUNK;
            self.query(cmd, chunk.len(), offset + start, chunk, 500, 2)?;
        }
        Ok(())
    }

    fn read_config(&self) -> Result<Vec<u8>, String> {
        self.read_block(CMD_READ_CONFIG, V2_CONFIG_LEN, 0)
    }

    fn stream_frame(&mut self, frame: &[u8]) -> Result<(), String> {
        if frame.len() != 3 * V2_MAP_SIZE {
            return Err("frame must be 384 bytes".into());
        }
        self.write_block(CMD_DIRECT, frame, 0)
    }

    fn stream_end(&mut self) -> Result<(), String> {
        self.query(CMD_DIRECT_END, 0, 0, &[], 500, 2)?;
        Ok(())
    }

    fn set_effect(&mut self, fields: &FirmwareFields) -> Result<String, String> {
        let mut config = self.read_config()?;
        if config.len() < V2_CONFIG_LEN {
            return Err("short config read".into());
        }
        config[0] = 0;
        config[1] = firmware_mode_id(&fields.mode);
        config[2] = fields.brightness.min(4);
        config[3] = fields.speed.min(4);
        if let Some(direction) = fields.direction {
            config[4] = direction & 0xFF;
        }
        config[5] = if fields.random { 1 } else { 0 };
        config[6] = fields.color.r;
        config[7] = fields.color.g;
        config[8] = fields.color.b;
        if let Some(variant) = fields.variant {
            config[18] = variant.min(3);
        }
        self.query(CMD_BEGIN, 0, 0, &[], 500, 2)?;
        self.write_block(CMD_WRITE_CONFIG, &config, 0)?;
        self.query(CMD_END, 0, 0, &[], 500, 2)?;
        let back = self.read_config()?;
        if back != config {
            return Err("config readback mismatch".into());
        }
        let color = parse_hex(&format!("#{:02x}{:02x}{:02x}", back[6], back[7], back[8]))
            .map(Rgb::hex)
            .unwrap_or_else(|| "?".into());
        Ok(format!(
            "firmware effect: mode={}, brightness={}, speed={}, colour={color}",
            crate::model::firmware_mode_name(back[1]),
            back[2],
            back[3]
        ))
    }

    fn set_custom(&mut self, frame: &[u8]) -> Result<(), String> {
        if frame.len() != 3 * V2_MAP_SIZE {
            return Err("frame must be 384 bytes".into());
        }
        let mut config = self.read_config()?;
        config[0] = 0;
        config[1] = firmware_mode_id("custom");
        config[18] = 0;
        self.query(CMD_BEGIN, 0, 0, &[], 500, 2)?;
        self.write_block(CMD_WRITE_CONFIG, &config, 0)?;
        self.write_block(CMD_WRITE_CUSTOM, frame, 0)?;
        self.query(CMD_END, 0, 0, &[], 500, 2)?;
        if self.read_config()? != config {
            return Err("config readback mismatch after custom write".into());
        }
        let back = self.read_block(CMD_READ_CUSTOM, 3 * V2_MAP_SIZE, 0)?;
        if back != frame {
            return Err("custom colour readback mismatch".into());
        }
        Ok(())
    }
}

impl Drop for V2Device {
    fn drop(&mut self) {
        unsafe { libc::close(self.fd) };
    }
}

fn open_device(path: &str) -> Result<RawFd, String> {
    let fd = open_raw(path, libc::O_RDWR).map_err(|error| {
        format!(
            "permission denied for {path}: {error}. Install linux/60-ak820.rules and reload udev, or run with sufficient permissions."
        )
    })?;
    Ok(fd)
}

fn command_allowed(cmd: u8) -> bool {
    matches!(
        cmd,
        CMD_BEGIN
            | CMD_END
            | CMD_READ_CAPS
            | CMD_READ_CONFIG
            | CMD_WRITE_CONFIG
            | CMD_READ_KEYMAP
            | CMD_READ_CUSTOM
            | CMD_WRITE_CUSTOM
            | CMD_DIRECT
            | CMD_DIRECT_END
            | CMD_READ_1B
    )
}

fn range_allowed(cmd: u8, start: usize, end: usize) -> bool {
    let ranges: &[(usize, usize)] = match cmd {
        CMD_READ_CAPS => &[(0, 0x22)],
        CMD_READ_CONFIG => &[(0, 0x80)],
        CMD_WRITE_CONFIG => &[(0, 0x1D)],
        CMD_READ_KEYMAP => &[(0, 3 * V2_MAP_SIZE)],
        CMD_READ_CUSTOM | CMD_WRITE_CUSTOM => &[
            (0, 3 * V2_MAP_SIZE),
            (0x200, 0x200 + 3 * V2_MAP_SIZE),
            (0x400, 0x400 + 3 * V2_MAP_SIZE),
        ],
        CMD_DIRECT => &[(0, 3 * V2_MAP_SIZE)],
        CMD_READ_1B => &[(0, 0x80)],
        CMD_BEGIN | CMD_END | CMD_DIRECT_END => &[(0, 0)],
        _ => &[(0, 0)],
    };
    ranges
        .iter()
        .any(|(low, high)| *low <= start && end <= *high)
}
