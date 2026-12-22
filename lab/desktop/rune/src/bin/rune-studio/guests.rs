use super::{PAGES, WIDTH, stream::Mailbox};
use rune::{Key, KeyEvent};
use rune_image::Pixels;
use std::{
    env, fmt,
    io::{self, Write},
    process::{Child, ChildStdout, Command, Stdio},
    time::{Duration, Instant},
};

pub struct Guests {
    child: Child,
    pub frames: Mailbox,
    pub pixels: [Pixels; 2],
    pub lost: [bool; 2],
    pub left: u32,
    pub displayed: u32,
    pending: Option<u32>,
    click_on_present: Option<(usize, u32, u32, Instant)>,
    pub preview: bool,
    pub dragging: bool,
}

impl Guests {
    pub fn launch() -> io::Result<(Self, ChildStdout)> {
        let exe = env::var_os("TRIAL_CEF").ok_or_else(|| io::Error::other("missing TRIAL_CEF"))?;
        let mut command = Command::new(exe);
        if env::var_os("TRIAL_SYSTEM_EXTENSIONS").is_none() {
            command.arg("--disable-extensions");
        }
        if env::var_os("TRIAL_FULL_FRAMES").is_none() {
            command.env("TRIAL_BANDS", "1");
        }
        let mut child = command
            .env("TRIAL_STREAM", "1")
            .env(
                "TRIAL_AX",
                env::var_os("TRIAL_AX").unwrap_or_else(|| "1".into()),
            )
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()?;
        let pipe = child.stdout.take().unwrap();
        let mut guests = Self {
            child,
            frames: Mailbox::default(),
            pixels: [Pixels::new(), Pixels::new()],
            lost: [false; 2],
            left: WIDTH / 2,
            displayed: WIDTH / 2,
            pending: None,
            click_on_present: None,
            preview: env::var_os("TRIAL_RUNE_REFLOW").is_none(),
            dragging: false,
        };
        guests.send(format_args!("open"));
        Ok((guests, pipe))
    }

    pub fn send(&mut self, command: fmt::Arguments<'_>) {
        let input = self.child.stdin.as_mut().unwrap();
        if let Err(error) = writeln!(input, "{command}").and_then(|_| input.flush()) {
            eprintln!("CEF input: {error}");
        }
    }

    pub fn close(&mut self) {
        // Closing stdin also requests orderly shutdown if writing quit failed.
        if self.child.stdin.is_some() {
            self.send(format_args!("quit"));
            self.child.stdin.take();
            if let Err(error) = self.child.wait() {
                eprintln!("CEF shutdown: {error}");
            }
        }
    }

    pub fn resize(&mut self, left: u32) {
        if self.left != left {
            self.click_on_present = None;
        }
        self.left = left;
        if !self.dragging && self.pending.is_none() && left != self.displayed {
            self.pending = Some(left);
            self.send(format_args!("split {left}"));
        }
    }

    // One outstanding resize. Present a new geometry only when both live panes
    // match, then request the latest drag position, skipping intermediate sizes.
    pub fn refresh(&mut self) -> bool {
        let left = self.pending.unwrap_or(self.displayed);
        let widths = [left, WIDTH - left];
        let mut frames = self.frames.lock().unwrap();
        let mut changed = false;
        for (frame, lost) in frames.iter().zip(&mut self.lost) {
            changed |= frame.lost && !*lost;
            *lost |= frame.lost;
        }
        if self.pending.is_some()
            && frames
                .iter()
                .zip(widths)
                .any(|(f, w)| !f.lost && f.width != w)
        {
            return changed;
        }
        for ((frame, image), width) in frames.iter_mut().zip(&self.pixels).zip(widths) {
            if frame.width == width {
                frame.present(image);
                changed = true;
            }
        }
        drop(frames);
        if self.pending.take().is_some() {
            self.displayed = left;
            self.resize(self.left);
            if self.pending.is_none()
                && let Some((index, x, y, at)) = self.click_on_present.take()
                && !self.dragging
                && !self.lost[index]
                && at.elapsed() <= Duration::from_millis(150)
            {
                self.send(format_args!("click {} {x} {y}", PAGES[index]));
            }
        }
        changed
    }

    pub fn cancel_click(&mut self, page: &str) {
        if self
            .click_on_present
            .is_some_and(|(i, ..)| PAGES[i] == page)
        {
            self.click_on_present = None;
        }
    }

    pub fn click(&mut self, index: usize, x: u32, y: u32) -> bool {
        if self.dragging || self.lost[index] {
            return false;
        }
        if self.pending.is_some() {
            // Coordinates belong to the destination only in preview mode.
            if !self.preview {
                return false;
            }
            self.click_on_present = Some((index, x, y, Instant::now()));
        } else {
            self.send(format_args!("click {} {x} {y}", PAGES[index]));
        }
        true
    }

    pub fn text(&mut self, page: &str, text: &str) {
        if self.pending.is_some() || self.dragging {
            return;
        }
        for unit in text.encode_utf16() {
            self.send(format_args!("key {page} {unit}"));
        }
    }

    pub fn key(&mut self, page: &str, event: &KeyEvent) -> bool {
        if self.pending.is_some() || self.dragging {
            return false;
        }
        let code = match &event.key {
            Key::Text(text) if !event.is_command_chord() => {
                self.text(page, text);
                return true;
            }
            Key::Backspace => 8,
            Key::Tab => 9,
            Key::Enter => 13,
            Key::Escape => 27,
            Key::Delete => 127,
            Key::Left => 37,
            Key::Up => 38,
            Key::Right => 39,
            Key::Down => 40,
            _ => return false,
        };
        let command = if (37..=40).contains(&code) {
            "arrow"
        } else {
            "key"
        };
        self.send(format_args!("{command} {page} {code}"));
        true
    }
}

impl Drop for Guests {
    fn drop(&mut self) {
        self.close();
    }
}
