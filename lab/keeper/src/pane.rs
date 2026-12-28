use std::collections::VecDeque;
use std::ffi::c_void;
use std::fmt::Write as _;
use std::fs::File;
use std::io::{self, Read, Write};
use std::os::fd::{AsRawFd, FromRawFd};
use std::os::unix::process::{CommandExt, ExitStatusExt};
use std::path::Path;
use std::process::{Child, Command, ExitStatus};
use std::ptr;

type Vt = *mut c_void;
const JOURNAL: usize = 65536;
const REPLY_LIMIT: usize = 16384;
unsafe extern "C" {
    fn vt_open(cols: u16, rows: u16, history: usize) -> Vt;
    fn vt_state(term: Vt, x: *mut u16, y: *mut u16, history: *mut usize) -> bool;
    fn pane_text(
        term: Vt,
        x: u16,
        y: u16,
        out: *mut u32,
        capacity: usize,
        colors: *const Colors,
        cell: *mut Cell,
    ) -> usize;
    fn pane_colors(term: Vt, colors: *mut Colors);
    fn subscribe(
        term: Vt,
        context: *mut c_void,
        reply: unsafe extern "C" fn(Vt, *mut c_void, *const u8, usize),
    ) -> bool;
    fn ghostty_terminal_vt_write(term: Vt, data: *const u8, len: usize);
    fn ghostty_terminal_resize(term: Vt, cols: u16, rows: u16, width: u32, height: u32) -> i32;
    fn ghostty_terminal_free(term: Vt);
}

#[repr(C)]
struct Colors {
    fg: u32,
    bg: u32,
    palette: [[u8; 3]; 256],
    cursor: bool,
    reverse: bool,
}

#[repr(C)]
#[derive(Default)]
struct Cell {
    fg: u32,
    bg: u32,
    flags: u16,
    width: u8,
    wrapped: bool,
}

// Sparse additions to the physical, right-trimmed LF rows. Positions are
// zero-based row-major cell indices, never UTF-8 byte offsets. Ordinary cells
// occupy one column and one UTF-16 unit; wraps give the exclusive end column
// (a wide character may leave a spacer at the right margin).
struct Grid {
    colors: Colors,
    wraps: Vec<u32>,
    clusters: Vec<[u32; 3]>,
    styles: Vec<[u32; 5]>,
}

impl Grid {
    fn record(&mut self, pos: u32, cell: Cell, units: u32) {
        let width = u32::from(cell.width);
        if width == 0 {
            if let Some(end) = self.wraps.last_mut()
                && *end == pos + 1
            {
                *end = pos;
            }
            return;
        }
        if width != 1 || units != 1 {
            self.clusters.push([pos, width, units]);
        }
        if cell.fg == self.colors.fg && cell.bg == self.colors.bg && cell.flags == 0 {
            return;
        }
        let flags = u32::from(cell.flags);
        if let Some([start, len, fg, bg, style]) = self.styles.last_mut()
            && *start + *len == pos
            && (*fg, *bg, *style) == (cell.fg, cell.bg, flags)
        {
            *len += width;
        } else {
            self.styles.push([pos, width, cell.fg, cell.bg, flags]);
        }
    }
}

#[derive(Default)]
struct Replies {
    queue: VecDeque<u8>,
    sent: u64,
    overflow: bool,
}

// The parser calls synchronously; never block PTY drainage inside this callback.
unsafe extern "C" fn reply(_: Vt, ptr: *mut c_void, data: *const u8, len: usize) {
    let r = unsafe { &mut *ptr.cast::<Replies>() };
    if len > REPLY_LIMIT - r.queue.len() {
        r.overflow = true;
    } else {
        r.queue
            .extend(unsafe { std::slice::from_raw_parts(data, len) });
    }
}

#[derive(Default)]
struct Grant {
    holder: Option<u64>,
    generation: u64,
}
impl Grant {
    fn release(&mut self, id: Option<u64>) {
        if id.is_none() || self.holder == id {
            self.holder = None;
            self.generation += 1;
        }
    }
    fn matches(&self, id: u64, gen_str: &str) -> bool {
        self.holder == Some(id) && gen_str.parse() == Ok(self.generation)
    }
}

pub struct Pane {
    child: Child,
    pidfd: Option<File>,
    master: File,
    term: Vt,
    replies: Box<Replies>,
    exit: Option<ExitStatus>,
    drained: bool,
    cols: u16,
    rows: u16,
    writer: Grant,
    size: Grant,
    next_key: u64,
    journal: VecDeque<u8>,
    offset: u64,
    pub revision: u64,
    pub name: String,
    parked: bool,
}

impl Pane {
    pub fn open(index: usize, home: &Path, cwd: &Path) -> io::Result<Self> {
        let (cols, rows) = (120, 40);
        let (mut master, mut slave) = (-1, -1);
        let size = libc::winsize {
            ws_row: rows,
            ws_col: cols,
            ws_xpixel: 0,
            ws_ypixel: 0,
        };
        if unsafe { libc::openpty(&mut master, &mut slave, ptr::null_mut(), ptr::null(), &size) }
            < 0
        {
            return Err(io::Error::last_os_error());
        }
        let tty = unsafe { File::from_raw_fd(slave) };
        let file = unsafe { File::from_raw_fd(master) };
        unsafe {
            if libc::fcntl(master, libc::F_SETFD, libc::FD_CLOEXEC) < 0
                || libc::fcntl(slave, libc::F_SETFD, libc::FD_CLOEXEC) < 0
                || libc::fcntl(master, libc::F_SETFL, libc::O_NONBLOCK) < 0
            {
                return Err(io::Error::last_os_error());
            }
        }
        let mut cmd = Command::new("/bin/bash");
        cmd.args(["--noprofile", "--norc", "-i"])
            .current_dir(cwd)
            .env_clear()
            .env("HOME", home)
            .env("TMPDIR", home)
            .env("TMUX_TMPDIR", home)
            .env("PATH", format!("{}/bin:/usr/local/bin:/usr/bin:/bin", home.display()))
            .env("HISTFILE", "/dev/null")
            .env("LANG", "C.UTF-8")
            .env("TERM", "xterm-256color")
            .env("PS1", "lab $ ")
            .stdin(tty.try_clone()?)
            .stdout(tty.try_clone()?)
            .stderr(tty);
        unsafe {
            cmd.pre_exec(|| {
                if libc::setsid() < 0 || libc::ioctl(0, libc::TIOCSCTTY, 0) < 0 {
                    return Err(io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let mut child = cmd.spawn()?;
        let fd = unsafe { libc::syscall(libc::SYS_pidfd_open, child.id(), 0) };
        if fd < 0 {
            let cause = io::Error::last_os_error();
            let _ = child.kill();
            let _ = child.wait();
            return Err(cause);
        }
        let pidfd = Some(unsafe { File::from_raw_fd(fd as i32) });
        let term = unsafe { vt_open(cols, rows, 10_000) };
        let mut replies = Box::<Replies>::default();
        assert!(unsafe { subscribe(term, ptr::from_mut(&mut *replies).cast(), reply) });
        Ok(Self {
            child,
            pidfd,
            master: file,
            term,
            replies,
            exit: None,
            drained: false,
            cols,
            rows,
            writer: Grant::default(),
            size: Grant::default(),
            next_key: 1,
            journal: VecDeque::new(),
            offset: 0,
            revision: 1,
            name: format!("pane-{index}"),
            parked: false,
        })
    }

    pub fn interest(&self) -> libc::pollfd {
        libc::pollfd {
            fd: if self.drained {
                -1
            } else {
                self.master.as_raw_fd()
            },
            events: libc::POLLIN
                | if self.replies.queue.is_empty() {
                    0
                } else {
                    libc::POLLOUT
                },
            revents: 0,
        }
    }

    pub fn child_interest(&self) -> libc::pollfd {
        libc::pollfd {
            fd: self.pidfd.as_ref().filter(|_| self.exit.is_none()).map_or(-1, AsRawFd::as_raw_fd),
            events: libc::POLLIN,
            revents: 0,
        }
    }

    pub fn pump(&mut self, events: i16, exited: bool) -> io::Result<()> {
        // Observe exit independently of PTY EOF. Retain the waitable leader
        // until EOF pins down the session ID: termination while a descendant
        // holds the slave must never target a newly reused numeric PID.
        if exited {
            let mut info: libc::siginfo_t = unsafe { std::mem::zeroed() };
            let rc = unsafe {
                libc::waitid(
                    libc::P_PID,
                    self.child.id(),
                    &mut info,
                    libc::WEXITED | libc::WNOWAIT,
                )
            };
            if rc < 0 {
                return Err(io::Error::last_os_error());
            }
            let status = unsafe { info.si_status() };
            self.exit = Some(ExitStatus::from_raw(match info.si_code {
                libc::CLD_EXITED => status << 8,
                libc::CLD_DUMPED => status | 0x80,
                _ => status,
            }));
            self.revision += 1;
        }
        if events & (libc::POLLIN | libc::POLLHUP | libc::POLLERR) != 0 {
            // At most one slab per ready pane per turn, even for a continuous producer.
            let mut buf = [0; 16384];
            match self.master.read(&mut buf) {
                Ok(0) => self.drained = true,
                Ok(n) => {
                    let discard = (self.journal.len() + n).saturating_sub(JOURNAL);
                    self.journal.drain(..discard);
                    self.journal.extend(&buf[..n]);
                    unsafe { ghostty_terminal_vt_write(self.term, buf.as_ptr(), n) };
                    self.offset += n as u64;
                }
                Err(e) if e.raw_os_error() == Some(libc::EIO) => self.drained = true,
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => return Ok(()),
                Err(e) => return Err(e),
            }
            self.revision += 1;
        }
        if self.drained && self.exit.is_some() && self.pidfd.is_some() {
            self.child.wait()?;
            self.pidfd = None;
        }
        if !self.drained && !self.replies.queue.is_empty() {
            match self.master.write(self.replies.queue.as_slices().0) {
                Ok(n) => {
                    self.replies.queue.drain(..n);
                    self.replies.sent += n as u64;
                }
                Err(e)
                    if e.kind() == io::ErrorKind::WouldBlock
                        || e.raw_os_error() == Some(libc::EIO) => {}
                Err(e) => return Err(e),
            }
        }
        Ok(())
    }

    pub fn revoke(&mut self, id: Option<u64>) {
        let old = (self.writer.generation, self.size.generation);
        self.writer.release(id);
        self.size.release(id);
        if old != (self.writer.generation, self.size.generation) {
            self.revision += 1;
        }
    }

    pub fn inventory(&self) -> String {
        let status = match self.exit {
            None if self.drained => "pending".to_string(),
            None => "running".to_string(),
            Some(s) => match s.code() {
                Some(code) => format!("exit:{code}"),
                None => format!("signal:{}", s.signal().unwrap()),
            },
        };
        format!(
            "{} {} {} {} {} {} {}",
            self.revision,
            self.offset,
            self.writer.generation,
            self.size.generation,
            self.child.id(),
            status,
            self.drained as u8
        )
    }

    pub fn describe(&self) -> String {
        let state = if self.exit.is_some() || self.drained {
            "closed"
        } else if self.parked {
            "parked"
        } else {
            "live"
        };
        let owner = |grant: &Grant| if grant.holder.is_some() { "held" } else { "free" };
        format!("{} {state} {}x{} {} {} {}", self.name, self.cols, self.rows,
            owner(&self.writer), owner(&self.size), self.inventory())
    }

    pub fn session(&self) -> Option<i32> {
        self.pidfd.as_ref().map(|_| self.child.id() as i32)
    }

    fn capture(&self, mut grid: Option<&mut Grid>) -> String {
        let mut text = String::with_capacity(self.rows as usize * self.cols as usize);
        let mut chars = [0; 8];
        let mut extended = Vec::new();
        for row in 0..self.rows {
            for col in 0..self.cols {
                let mut cell = Cell::default();
                let (colors, attrs) = match &grid {
                    Some(g) => (ptr::from_ref(&g.colors), ptr::from_mut(&mut cell)),
                    None => (ptr::null(), ptr::null_mut()),
                };
                let read = |buf: &mut [u32]| unsafe {
                    pane_text(self.term, col, row, buf.as_mut_ptr(), buf.len(), colors, attrs)
                };
                let n = read(&mut chars);
                if n == usize::MAX {
                    continue;
                }
                let mut units = 0;
                if n == 0 {
                    text.push(' ');
                    units = 1;
                } else {
                    let cluster = if n > chars.len() {
                        extended.resize(n, 0);
                        read(&mut extended);
                        &extended[..]
                    } else {
                        &chars[..n]
                    };
                    for &v in cluster {
                        let c = char::from_u32(v)
                            .filter(|c| !c.is_control())
                            .unwrap_or(char::REPLACEMENT_CHARACTER);
                        text.push(c);
                        units += c.len_utf16() as u32;
                    }
                }
                if let Some(g) = &mut grid {
                    let base = u32::from(row) * u32::from(self.cols);
                    if cell.wrapped {
                        g.wraps.push(base + u32::from(self.cols));
                    }
                    g.record(base + u32::from(col), cell, units);
                }
            }
            text.truncate(text.trim_end_matches(' ').len());
            text.push('\n');
        }
        text
    }

    // Conditional fetch: polling an idle shell never walks its cells. The JSON
    // extension contains numbers and booleans only; terminal text stays hex.
    pub fn grid(&self, epoch: &str, since: u64) -> String {
        if since == self.revision {
            return format!("unchanged {epoch} {since}\n");
        }
        let (mut x, mut y, mut history) = (0, 0, 0);
        let alternate = unsafe { vt_state(self.term, &mut x, &mut y, &mut history) };
        let mut grid = Grid {
            colors: Colors {
                fg: 0,
                bg: 0,
                palette: [[0; 3]; 256],
                cursor: false,
                reverse: false,
            },
            wraps: Vec::new(),
            clusters: Vec::new(),
            styles: Vec::new(),
        };
        unsafe { pane_colors(self.term, &mut grid.colors) };
        let text = self.capture(Some(&mut grid));
        let colors = grid.colors;
        let mut line = format!(
            "grid-v1 {epoch} {} {} {} {{\"cols\":{},\"rows\":{},\"x\":{x},\"y\":{y},\
             \"alternate\":{alternate},\"cursor\":{},\"reverse\":{},\"fg\":{},\"bg\":{},\"wraps\":[",
            self.revision, self.writer.generation, hex::encode(text), self.cols, self.rows,
            colors.cursor, colors.reverse, colors.fg, colors.bg
        );
        for (i, end) in grid.wraps.iter().enumerate() {
            if i > 0 {
                line.push(',');
            }
            write!(line, "{end}").unwrap();
        }
        line.push_str("],\"clusters\":[");
        for (i, [pos, width, units]) in grid.clusters.iter().enumerate() {
            if i > 0 {
                line.push(',');
            }
            write!(line, "[{pos},{width},{units}]").unwrap();
        }
        line.push_str("],\"styles\":[");
        for (i, [pos, len, fg, bg, flags]) in grid.styles.iter().enumerate() {
            if i > 0 {
                line.push(',');
            }
            write!(line, "[{pos},{len},{fg},{bg},{flags}]").unwrap();
        }
        line.push_str("]}\n");
        line
    }

    pub fn screen(&self, epoch: &str, evicted: u64) -> String {
        let (mut x, mut y, mut history) = (0, 0, 0);
        let alt = unsafe { vt_state(self.term, &mut x, &mut y, &mut history) };
        let text = self.capture(None);
        let fg = unsafe { libc::tcgetpgrp(self.master.as_raw_fd()) };
        format!(
            "screen {epoch} {} {fg} {} {} {x} {y} {} {history} {} {} {evicted} {}\n",
            self.inventory(),
            self.cols,
            self.rows,
            alt as u8,
            self.replies.sent,
            self.replies.overflow as u8,
            hex::encode(text)
        )
    }

    pub fn command(&mut self, id: u64, parts: &[&str]) -> String {
        if let ["tail", begin] = parts {
            let Ok(from) = begin.parse::<u64>() else {
                return "invalid\n".into();
            };
            if from > self.offset {
                return "future\n".into();
            }
            let floor = self.offset - self.journal.len() as u64;
            let start = floor.max(from);
            let tag = if from < floor { "gap" } else { "tail" };
            let data = &self.journal.make_contiguous()[(start - floor) as usize..];
            return format!("{tag} {start} {} {}\n", self.offset, hex::encode(data));
        }
        if self.drained || self.exit.is_some() {
            return "closed\n".into();
        }
        let result = match parts {
            ["park"] => {
                self.parked = true;
                self.revoke(None);
                return "parked\n".into();
            }
            ["resume"] => {
                self.parked = false;
                "live\n".into()
            }
            _ if self.parked => return "parked\n".into(),
            [kind @ ("writer" | "size"), expected] => {
                let grant = if *kind == "writer" {
                    &mut self.writer
                } else {
                    &mut self.size
                };
                if expected.parse() != Ok(grant.generation) {
                    return "stale\n".into();
                }
                grant.generation += 1;
                grant.holder = Some(id);
                if *kind == "writer" {
                    self.next_key = 1;
                }
                format!("granted {}\n", grant.generation)
            }
            ["key", generation, seq, bytes] => {
                if !self.writer.matches(id, generation) {
                    return "stale\n".into();
                }
                if seq.parse() != Ok(self.next_key) {
                    return "out-of-order\n".into();
                }
                if !self.replies.queue.is_empty() {
                    return "busy\n".into();
                }
                let Ok(data) = hex::decode(bytes) else {
                    return "invalid\n".into();
                };
                return match self.master.write(&data) {
                    Ok(n) => {
                        self.next_key += 1;
                        if n == data.len() {
                            format!("written {n}\n")
                        } else {
                            format!("partial {n}\n")
                        }
                    }
                    Err(e) if e.kind() == io::ErrorKind::WouldBlock => "busy\n".into(),
                    Err(_) => "unknown\n".into(),
                };
            }
            ["resize", generation, w, h] => {
                if !self.size.matches(id, generation) {
                    return "stale\n".into();
                }
                let (Ok(cols @ 10..=240), Ok(rows @ 2..=80)) = (w.parse(), h.parse()) else {
                    return "invalid\n".into();
                };
                let size = libc::winsize {
                    ws_row: rows,
                    ws_col: cols,
                    ws_xpixel: 0,
                    ws_ypixel: 0,
                };
                if unsafe { libc::ioctl(self.master.as_raw_fd(), libc::TIOCSWINSZ, &size) } < 0 {
                    return "closed\n".into();
                }
                assert_eq!(
                    unsafe { ghostty_terminal_resize(self.term, cols, rows, 8, 16) },
                    0
                );
                (self.cols, self.rows) = (cols, rows);
                "resized\n".into()
            }
            _ => return "invalid\n".into(),
        };
        self.revision += 1;
        result
    }
}

impl Drop for Pane {
    fn drop(&mut self) {
        if self.exit.is_none() {
            let _ = self.child.kill();
        }
        if self.pidfd.is_some() {
            let _ = self.child.wait();
        }
        unsafe { ghostty_terminal_free(self.term) }
    }
}
