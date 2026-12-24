use super::{Event, Scene};
use async_channel::Sender;
use gpui::{App, RenderImage};
use image::{Frame, RgbaImage};
use std::{
    env,
    io::{self, Read, Write},
    process::{Child, Command, Stdio},
    sync::Arc,
    thread,
    time::Instant,
};

pub const PAGES: [&str; 2] = ["work", "review"];

// The pipe carries BGRA, which is also GPUI's decoded image format. Retain a
// canonical surface only for band updates. Never render an incomplete pair.
fn listen(mut pipe: impl Read, tx: &Sender<Event>, scene: Scene) -> io::Result<()> {
    let mut previous: [Vec<u8>; 2] = Default::default();
    let logical = if scene == Scene::Workspace { 960 } else { 480 };
    let adaptive = scene == Scene::Studio && env::var_os("TRIAL_ADAPTIVE").is_some();
    loop {
        let mut bytes = [0; 12];
        pipe.read_exact(&mut bytes)?;
        let word = |i: usize| u32::from_le_bytes(bytes[i..i + 4].try_into().unwrap());
        let (tag, width, packed) = (word(0), word(4), word(8));
        let bands = tag >> 31 != 0;
        let i = (tag & 0x7fff_ffff) as usize;
        let (top, rows) = (packed >> 16, packed & 65535);
        if i > 1 {
            return Err(io::ErrorKind::InvalidData.into());
        }
        let event = if width == 0 && packed == 0 {
            Event::Lost(i)
        } else {
            let height = if adaptive && !bands { rows } else { logical };
            if width == 0
                || height < logical
                || height > 960
                || width > if adaptive { 1600 } else { 1280 }
                || rows == 0
                || top + rows > height
                || (!bands && rows != height)
            {
                return Err(io::ErrorKind::InvalidData.into());
            }
            let len = (width * height * 4) as usize;
            let buffer = &mut previous[i];
            if rows == height {
                buffer.resize(len, 0)
            } else if len != buffer.len() {
                return Err(io::ErrorKind::InvalidData.into());
            }
            let start = (top * width * 4) as usize;
            pipe.read_exact(&mut buffer[start..start + (rows * width * 4) as usize])?;
            let data = if bands {
                buffer.clone()
            } else {
                std::mem::take(buffer)
            };
            let frame = Frame::new(RgbaImage::from_raw(width, height, data).unwrap());
            let dip = (width * logical + height / 2) / height;
            Event::Paint(i, dip, Arc::new(RenderImage::new(vec![frame])))
        };
        if tx.send_blocking(event).is_err() {
            return Ok(());
        }
    }
}

pub struct Browser {
    child: Child,
    pub images: [Option<Arc<RenderImage>>; 2],
    next: [Option<Arc<RenderImage>>; 2],
    pub lost: [bool; 2],
    pub shown: u32,
    pub target: u32,
    pending: Option<u32>,
    pub preview: bool,
    pub dragging: bool,
    click: Option<(Instant, String)>,
}

impl Browser {
    pub fn open(scene: Scene, tx: Sender<Event>) -> Self {
        let mut cmd = Command::new(env::var_os("TRIAL_CEF").expect("set TRIAL_CEF"));
        if env::var_os("DISPLAY").is_none() {
            cmd.arg("--ozone-platform=wayland");
        }
        if scene == Scene::Studio {
            if env::var_os("TRIAL_SYSTEM_EXTENSIONS").is_none() {
                cmd.arg("--disable-extensions");
            }
            if env::var_os("TRIAL_FULL_FRAMES").is_none() {
                cmd.env("TRIAL_BANDS", "1");
            }
            cmd.env(
                "TRIAL_AX",
                env::var_os("TRIAL_AX").unwrap_or_else(|| "1".into()),
            );
        }
        let mut child = cmd
            .env("TRIAL_STREAM", "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .expect("start CEF");
        let pipe = child.stdout.take().unwrap();
        thread::spawn(move || {
            if let Err(e) = listen(pipe, &tx, scene)
                && e.kind() != io::ErrorKind::UnexpectedEof
            {
                eprintln!("paint pipe: {e}")
            }
            let _ = tx.send_blocking(Event::Stopped);
        });
        let width = if scene == Scene::Workspace { 1280 } else { 550 };
        let mut browser = Self {
            child,
            images: Default::default(),
            next: Default::default(),
            lost: [false; 2],
            shown: width,
            target: width,
            pending: None,
            preview: scene == Scene::Studio && env::var_os("TRIAL_GPUI_REFLOW").is_none(),
            dragging: false,
            click: None,
        };
        browser.send("open");
        browser
    }
    pub fn send(&mut self, cmd: &str) {
        if let Some(input) = &mut self.child.stdin
            && let Err(e) = writeln!(input, "{cmd}")
        {
            eprintln!("CEF input: {e}");
        }
    }
    pub fn terminate(&mut self) {
        self.child.kill().expect("kill private browser");
    }
    pub fn resize(&mut self, left: u32) {
        self.target = left.clamp(300, 800);
        self.click = None;
        if !self.dragging && self.pending.is_none() && self.target != self.shown {
            self.pending = Some(self.target);
            self.send(&format!("split {}", self.target));
        }
    }
    pub fn click(&mut self, i: usize, x: u32, y: u32) {
        if self.lost[i] || self.dragging {
            return;
        }
        let cmd = format!("click {} {x} {y}", PAGES[i]);
        if self.pending.is_none() {
            self.send(&cmd)
        } else if self.preview {
            self.click = Some((Instant::now(), cmd))
        }
    }
    pub fn blur(&mut self) {
        self.click = None;
        self.send("blur");
    }
    pub fn key(&mut self, i: usize, kind: &str, code: u16) {
        if !self.lost[i] && !self.dragging && self.pending.is_none() {
            self.send(&format!("{kind} {} {code}", PAGES[i]));
        }
    }
    pub fn paint(&mut self, i: usize, width: u32, image: Arc<RenderImage>, cx: &mut App) {
        let goal = self.pending.unwrap_or(self.shown);
        if self.lost[i] || width != if i == 0 { goal } else { 1100 - goal } {
            return;
        }
        self.next[i] = Some(image);
        if self.pending.is_some() && (0..2).any(|j| !self.lost[j] && self.next[j].is_none()) {
            return;
        }
        for j in 0..2 {
            if let Some(new) = self.next[j].take()
                && let Some(old) = self.images[j].replace(new)
            {
                cx.drop_image(old, None);
            }
        }
        if let Some(left) = self.pending.take() {
            self.shown = left;
            if self.target != left {
                self.resize(self.target)
            } else if let Some((then, cmd)) = self.click.take()
                && then.elapsed().as_millis() <= 150
            {
                self.send(&cmd);
            }
        }
    }
}
impl Drop for Browser {
    fn drop(&mut self) {
        if self.child.try_wait().ok().flatten().is_none() {
            self.send("quit");
            self.child.stdin.take();
            let _ = self.child.wait();
        }
    }
}
