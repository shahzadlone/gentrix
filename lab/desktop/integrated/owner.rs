//! Two real PTYs, one owner. Desktop clients can come and go without inheriting a writer.
use std::ffi::{c_int, c_void};
use std::fmt::Write as _;
use std::fs::File;
use std::io::{self, Read, Write};
use std::os::fd::{AsRawFd, FromRawFd};
use std::os::unix::process::CommandExt;
use std::process::{Child, Command, Stdio};
use std::ptr;
use std::sync::mpsc::{SyncSender, sync_channel};
use std::thread;

const COLS: u16 = 114;
const ROWS: u16 = 12;
type Vt = *mut c_void;

#[link(name = "util")]
unsafe extern "C" {
    fn openpty(
        master: *mut c_int,
        slave: *mut c_int,
        name: *mut u8,
        term: *const u8,
        size: *const u16,
    ) -> c_int;
    fn setsid() -> c_int;
    fn ioctl(fd: c_int, request: usize, arg: c_int) -> c_int;
    fn fcntl(fd: c_int, cmd: c_int, arg: c_int) -> c_int;
    fn kill(pid: c_int, sig: c_int) -> c_int;
    fn tcgetpgrp(fd: c_int) -> c_int;
    fn vt_open(cols: u16, rows: u16, history: usize) -> Vt;
    fn vt_state(term: Vt, x: *mut u16, y: *mut u16, history: *mut usize) -> bool;
    fn vt_text(term: Vt, x: u16, y: u32, out: *mut u32, capacity: usize) -> usize;
    fn vt_responses(term: Vt, fd: c_int);
    fn ghostty_terminal_vt_write(term: Vt, data: *const u8, len: usize);
    fn ghostty_terminal_free(term: Vt);
}

enum Event {
    Input(String),
    Output(usize, Vec<u8>),
    End(usize),
    Quit,
}

struct Pane {
    child: Child,
    master: File,
    term: Vt,
    closed: bool,
}

impl Pane {
    fn open(index: usize, tx: SyncSender<Event>) -> io::Result<Self> {
        let (mut master, mut slave) = (-1, -1);
        let size = [ROWS, COLS, 0, 0];
        unsafe {
            if openpty(
                &mut master,
                &mut slave,
                ptr::null_mut(),
                ptr::null(),
                size.as_ptr(),
            ) < 0
                || fcntl(master, 2, 1) < 0
                || fcntl(slave, 2, 1) < 0
            {
                return Err(io::Error::last_os_error());
            }
        }
        let master = unsafe { File::from_raw_fd(master) };
        let tty = unsafe { File::from_raw_fd(slave) };
        let mut cmd = Command::new("/bin/sh");
        cmd.env_clear()
            .env("HOME", std::env::current_dir()?)
            .env("PATH", "./bin:/usr/bin:/bin")
            .env("LANG", "C.UTF-8")
            .env("TERM", "xterm-256color")
            .env("PS1", "gentrix $ ")
            .arg("-i")
            .stdin(tty.try_clone()?)
            .stdout(tty.try_clone()?)
            .stderr(Stdio::from(tty));
        unsafe {
            cmd.pre_exec(|| {
                if setsid() < 0 || ioctl(0, 0x540e, 0) < 0 {
                    return Err(io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let child = cmd.spawn()?;
        let limit = if std::env::var_os("GENTRIX_LONG_HISTORY").is_some() {
            120_000
        } else {
            10_000
        };
        let term = unsafe { vt_open(COLS, ROWS, limit) };
        unsafe { vt_responses(term, master.as_raw_fd()) };
        let mut input = master.try_clone()?;
        thread::spawn(move || {
            let mut buf = [0; 16384];
            loop {
                match input.read(&mut buf) {
                    Ok(0) => break,
                    Ok(n) => {
                        if tx.send(Event::Output(index, buf[..n].to_vec())).is_err() {
                            return;
                        }
                    }
                    Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                    Err(_) => break,
                }
            }
            let _ = tx.send(Event::End(index));
        });
        Ok(Self {
            child,
            master,
            term,
            closed: false,
        })
    }

    fn project(&self, index: usize, start: Option<usize>) {
        let (mut x, mut y, mut history) = (0, 0, 0);
        let alt = unsafe { vt_state(self.term, &mut x, &mut y, &mut history) };
        let first = start.unwrap_or(history).min(history);
        let mut text = String::with_capacity(1500);
        let mut chars = [0; 64];
        for row in 0..ROWS {
            if row > 0 {
                text.push('\n');
            }
            for col in 0..COLS {
                // vt_text addresses the whole screen, including retained history.
                let physical = first as u32 + u32::from(row);
                let n =
                    unsafe { vt_text(self.term, col, physical, chars.as_mut_ptr(), chars.len()) };
                if n == 0 {
                    text.push(' ');
                }
                for &ch in &chars[..n] {
                    text.push(char::from_u32(ch).unwrap_or(char::REPLACEMENT_CHARACTER));
                }
            }
            text.truncate(text.trim_end_matches(' ').len());
        }
        let mut line = if start.is_some() {
            format!("scroll {index} {first} {history} ")
        } else {
            format!("grid {index} {x} {y} ")
        };
        for byte in text.bytes() {
            write!(line, "{byte:02x}").unwrap();
        }
        let foreground = unsafe { tcgetpgrp(self.master.as_raw_fd()) };
        println!("{line} {} {foreground} {alt} {history}", self.child.id());
    }
}

impl Drop for Pane {
    fn drop(&mut self) {
        if !self.closed {
            let group = unsafe { tcgetpgrp(self.master.as_raw_fd()) };
            if group > 1 {
                unsafe {
                    kill(-group, 1);
                }
            }
            let _ = self.child.kill();
        }
        let _ = self.child.wait();
        unsafe { ghostty_terminal_free(self.term) };
    }
}

fn main() -> io::Result<()> {
    let (tx, rx) = sync_channel(64);
    let mut panes = [Pane::open(0, tx.clone())?, Pane::open(1, tx.clone())?];
    thread::spawn(move || {
        for line in io::stdin().lines().map_while(Result::ok) {
            if line == "quit" || tx.send(Event::Input(line)).is_err() {
                break;
            }
        }
        let _ = tx.send(Event::Quit);
    });
    let mut bytes = Vec::new();
    for event in rx {
        match event {
            Event::Input(line) if line == "snapshot" => {
                for (i, pane) in panes.iter().enumerate() {
                    pane.project(i, None);
                }
            }
            Event::Input(line) if line.starts_with("scroll ") => {
                let mut args = line.split_whitespace().skip(1);
                if let (Some(index), Some(first)) = (
                    args.next().and_then(|s| s.parse::<usize>().ok()),
                    args.next().and_then(|s| s.parse::<usize>().ok()),
                ) {
                    if let Some(pane) = panes.get(index) {
                        pane.project(index, Some(first));
                    }
                }
            }
            Event::Input(line) => {
                let mut args = line.split_whitespace();
                let Some((index, hex)) = args
                    .next()
                    .and_then(|s| s.parse::<usize>().ok())
                    .zip(args.next())
                else {
                    continue;
                };
                let Some(pane) = panes.get_mut(index) else {
                    continue;
                };
                if pane.closed || hex.len() % 2 != 0 || !hex.is_ascii() {
                    continue;
                }
                bytes.clear();
                for pos in (0..hex.len()).step_by(2) {
                    bytes.push(
                        u8::from_str_radix(&hex[pos..pos + 2], 16)
                            .map_err(|_| io::ErrorKind::InvalidData)?,
                    );
                }
                pane.master.write_all(&bytes)?;
            }
            Event::Output(i, data) => {
                unsafe { ghostty_terminal_vt_write(panes[i].term, data.as_ptr(), data.len()) };
                panes[i].project(i, None);
            }
            Event::End(i) => {
                panes[i].closed = true;
                println!("closed {i}");
            }
            Event::Quit => break,
        }
    }
    Ok(())
}
