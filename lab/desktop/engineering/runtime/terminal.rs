//! One private keeper per space. Only create and grow start shells. Startup
//! attaches to the exact epoch and pane count in the catalog. Dropping this
//! client (including killing the runtime) does not stop the keeper or node.
use crate::Result as Check;
use serde_json::{Value, json};
use std::{
    env,
    fs::{self, File, TryLockError},
    io::{self, BufRead, BufReader, Write},
    os::{
        fd::AsRawFd,
        unix::{fs::symlink, net::UnixStream, process::CommandExt},
    },
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    thread,
    time::{Duration, Instant},
};

const TIMEOUT: Duration = Duration::from_secs(4);
const MAX_PANES: usize = 16;

fn check_count(count: usize) -> Check<()> {
    if !(1..=MAX_PANES).contains(&count) {
        return Err(format!("expected 1–{MAX_PANES} panes").into());
    }
    Ok(())
}

pub struct Terminal {
    root: PathBuf,
    binary: PathBuf,
    epoch: String,
    count: usize,
}

// The readiness pipe is private and closes on the runtime side after one
// line. Neither service inherits the desktop's environment, pipes or TTY.
fn launch(
    root: &Path,
    binary: &Path,
    pinned: Option<&str>,
    count: usize,
) -> Check<(Child, String)> {
    let count = count.to_string();
    let (role, arg) = match pinned {
        None => ("keeper", count.as_str()),
        Some(epoch) => ("node", epoch),
    };
    let mut cmd = Command::new(binary);
    cmd.args([role, arg])
        .current_dir(root)
        .env_clear()
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    unsafe {
        cmd.pre_exec(|| {
            if libc::setsid() < 0 || libc::dup2(1, 2) < 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let mut child = cmd.spawn()?;
    let ready = (|| -> Check<String> {
        let pipe = child.stdout.take().unwrap();
        let mut fd = libc::pollfd {
            fd: pipe.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        match unsafe { libc::poll(&mut fd, 1, TIMEOUT.as_millis() as i32) } {
            -1 => return Err(io::Error::last_os_error().into()),
            0 => return Err(format!("{role} startup timed out").into()),
            _ => {}
        }
        let mut line = String::new();
        BufReader::new(pipe).read_line(&mut line)?;
        let Some((epoch, actual)) = line
            .strip_prefix("ready ")
            .and_then(|s| s.strip_suffix('\n'))
            .and_then(|s| s.split_once(' '))
        else {
            return Err(format!("{role} failed: {}", line.trim_end()).into());
        };
        if actual != count {
            return Err(format!("expected {count} panes, {role} reported {actual}").into());
        }
        if pinned.is_some_and(|expected| expected != epoch) {
            return Err("node joined the wrong keeper".into());
        }
        // Test controls only. Never use these files to attach or signal a process.
        fs::write(
            root.join(format!("{role}.pid")),
            format!("{}\n", child.id()),
        )?;
        Ok(epoch.to_owned())
    })();
    match ready {
        Ok(epoch) => Ok((child, epoch)),
        Err(e) => {
            let _ = child.kill();
            let _ = child.wait();
            Err(e)
        }
    }
}

fn reap(mut child: Child) {
    thread::spawn(move || {
        let _ = child.wait();
    });
}

struct Control {
    socket: BufReader<UnixStream>,
    buf: String,
    parked: [bool; MAX_PANES],
}

struct Frame<'a> {
    shell: u32,
    offset: u64,
    writer: u64,
    size: u64,
    cols: u16,
    rows: u16,
    text_hex: &'a str,
}

impl Frame<'_> {
    fn text(&self) -> Check<String> {
        let mut text = String::from_utf8(hex::decode(self.text_hex)?)?;
        text.truncate(text.trim_end_matches('\n').len());
        Ok(text)
    }
}

impl Control {
    fn reply(&mut self) -> io::Result<&str> {
        self.buf.clear();
        self.socket.read_line(&mut self.buf)?;
        if self.buf.pop() != Some('\n') {
            return Err(io::ErrorKind::UnexpectedEof.into());
        }
        Ok(&self.buf)
    }

    fn ask(&mut self, command: &str) -> io::Result<&str> {
        writeln!(self.socket.get_mut(), "{command}")?;
        self.reply()
    }

    fn expect(&mut self, command: &str, expected: &str) -> Check<()> {
        let answer = self.ask(command)?;
        if answer != expected {
            return Err(format!("keeper expected {expected}, got {answer}").into());
        }
        Ok(())
    }

    // list-v1 (not the screen packet) carries the actual parked bit. This
    // exchange also confirms the admission FD reached the pinned keeper.
    fn open(path: &Path, epoch: &str, count: usize) -> io::Result<Self> {
        let stream = UnixStream::connect(path)?;
        stream.set_read_timeout(Some(TIMEOUT))?;
        stream.set_write_timeout(Some(TIMEOUT))?;
        let mut c = Self {
            socket: BufReader::new(stream),
            buf: String::new(),
            parked: [false; MAX_PANES],
        };
        if c.ask(&format!("list-v1 {epoch}"))? != format!("panes {epoch} {count}") {
            return Err(io::Error::other("wrong keeper epoch or pane count"));
        }
        for i in 0..count {
            let mut fields = c.reply()?.split_ascii_whitespace();
            if fields.next().and_then(|v| v.parse::<usize>().ok()) != Some(i) {
                return Err(io::Error::other("invalid keeper inventory"));
            }
            c.parked[i] = match fields.nth(1) {
                Some("parked") => true,
                Some("live" | "closed") => false,
                _ => return Err(io::Error::other("invalid keeper pane state")),
            };
        }
        Ok(c)
    }

    fn screen(&mut self, command: &str, epoch: &str) -> Check<Frame<'_>> {
        let mut fields = self.ask(command)?.split_ascii_whitespace();
        let frame: [&str; 20] = std::array::from_fn(|_| fields.next().unwrap_or_default());
        let [
            "screen",
            owner,
            _,
            offset,
            writer,
            size,
            shell,
            _,
            _,
            _,
            cols,
            rows,
            _,
            _,
            _,
            _,
            _,
            "0",
            _,
            text_hex,
        ] = frame
        else {
            return Err("invalid keeper screen or reply overflow".into());
        };
        if owner != epoch || text_hex.is_empty() || fields.next().is_some() {
            return Err("wrong owner or incomplete screen".into());
        }
        Ok(Frame {
            shell: shell.parse()?,
            offset: offset.parse()?,
            writer: writer.parse()?,
            size: size.parse()?,
            cols: cols.parse()?,
            rows: rows.parse()?,
            text_hex,
        })
    }

    fn join(&mut self, id: usize, epoch: &str) -> Check<Frame<'_>> {
        self.screen(&format!("join-v1 {id} {epoch}"), epoch)
    }

    fn prompt(&mut self, epoch: &str, suffix: &str) -> Check<()> {
        let deadline = Instant::now() + TIMEOUT;
        while !self.screen("get", epoch)?.text()?.ends_with(suffix) {
            if Instant::now() >= deadline {
                return Err("shell prompt timed out".into());
            }
            thread::sleep(Duration::from_millis(2));
        }
        Ok(())
    }

    fn grant(&mut self, kind: &str, current: u64) -> Check<u64> {
        let next = current + 1;
        self.expect(&format!("{kind} {current}"), &format!("granted {next}"))?;
        Ok(next)
    }

    fn line(&mut self, writer: u64, text: &str) -> Check<()> {
        // One printable line plus Enter. Stay inside the Linux canonical line
        // limit as well as the keeper's 16 KiB hex-encoded command limit.
        if text.len() >= 4096 || text.chars().any(char::is_control) {
            return Err("expected one printable line of at most 4095 bytes".into());
        }
        let grant = self.grant("writer", writer)?;
        self.expect(
            &format!("key {grant} 1 {}0d", hex::encode(text)),
            &format!("written {}", text.len() + 1),
        )
    }

    fn freeze(&mut self) -> Check<Value> {
        let result = self.ask("study freeze")?;
        let mut fields = result.split_ascii_whitespace();
        if fields.next() != Some("copy") {
            return Err(format!("cannot freeze terminal: {result}").into());
        }
        let ticket: u64 = fields.next().ok_or("missing copy ticket")?.parse()?;
        let bytes: usize = fields.next().ok_or("missing copy length")?.parse()?;
        let offset: u64 = fields.next().ok_or("missing copy offset")?.parse()?;
        // A UTF-8 scalar can straddle two pages. Decode only the complete,
        // ticket-matched snapshot, never a mix of old and new generations.
        let mut data = vec![0; bytes];
        const PAGE: usize = 16384;
        for (i, page) in data.chunks_mut(PAGE).enumerate() {
            let at = i * PAGE;
            let reply = self.ask(&format!("study read {ticket} {at}"))?;
            let encoded = reply
                .strip_prefix(&format!("page {ticket} {at} "))
                .ok_or("stale copy page")?;
            hex::decode_to_slice(encoded, page)?;
        }
        let mut copy = json!({"ticket":ticket,"bytes":bytes,"offset":offset});
        copy["text"] = Value::String(String::from_utf8(data)?);
        Ok(copy)
    }
}

fn request<T>(f: impl FnOnce() -> Check<T>) -> Result<T, String> {
    f().map_err(|e| format!("terminal: {e}"))
}

impl Terminal {
    pub fn create(root: &Path, stage: &Path, count: usize) -> Result<Self, String> {
        request(|| {
            check_count(count)?;
            let binary = stage.join("owner-candidate");
            let (mut keeper, epoch) = launch(root, &binary, None, count)?;
            let mut terminal = Self {
                root: root.to_owned(),
                binary,
                epoch,
                count,
            };
            if let Err(e) = terminal.start_node().and_then(|_| terminal.initialize()) {
                // Only the creator can unwind a failed initialization. No PID
                // file is trusted and no existing session is ever torn down.
                if terminal.stop().is_err() {
                    unsafe {
                        libc::kill(keeper.id() as i32, libc::SIGTERM);
                    }
                }
                let _ = keeper.wait();
                return Err(e);
            }
            reap(keeper);
            Ok(terminal)
        })
    }

    fn initialize(&self) -> Check<()> {
        // The keeper creates and validates its private home before readiness.
        let work = env::current_dir()?.join("work");
        let project = self.root.file_name().is_some_and(|s| s == "alpha") && work.is_dir();
        if project {
            let link = self.root.join("home/ridgeline");
            match fs::read_link(&link) {
                Ok(target) if target == work => {}
                Ok(_) => return Err("wrong Ridgeline directory".into()),
                Err(e) if e.kind() == io::ErrorKind::NotFound => symlink(&work, link)?,
                Err(e) => return Err(e.into()),
            }
        }
        for id in 0..self.count {
            self.initialize_pane(self.control()?, id, id == 0 && project)?;
        }
        Ok(())
    }

    fn initialize_pane(&self, mut c: Control, id: usize, project: bool) -> Check<()> {
        let writer = c.join(id, &self.epoch)?.writer;
        c.prompt(&self.epoch, "lab $")?;
        if project {
            c.line(writer, "cd ~/ridgeline && dirs")?;
            c.prompt(&self.epoch, "~/ridgeline\nlab $")?;
        }
        c.expect("study arm original", "armed")
    }

    pub fn attach(root: &Path, epoch: &str, count: usize) -> Result<Self, String> {
        request(|| {
            check_count(count)?;
            // Never accept the keeper CLI's unpinned "new" selector.
            if epoch.len() != 36 || !epoch.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') {
                return Err("invalid keeper epoch".into());
            }
            let terminal = Self {
                root: root.to_owned(),
                binary: env::current_exe()?.with_file_name("owner-candidate"),
                epoch: epoch.to_owned(),
                count,
            };
            terminal.control()?;
            Ok(terminal)
        })
    }

    fn start_node(&self) -> Check<()> {
        let (node, _) = launch(&self.root, &self.binary, Some(&self.epoch), self.count)?;
        reap(node);
        Ok(())
    }

    // One fresh admission per operation. Closing the FD releases its grants.
    // Only admission can be retried: no keys, resizes or other effects have
    // been sent yet. Even a partial PTY write is never automatically replayed.
    fn control(&self) -> Check<Control> {
        use io::ErrorKind::*;
        let path = self.root.join("control");
        match Control::open(&path, &self.epoch, self.count) {
            Ok(c) => return Ok(c),
            Err(e)
                if matches!(
                    e.kind(),
                    NotFound | ConnectionRefused | ConnectionReset | BrokenPipe | UnexpectedEof
                ) => {}
            Err(e) => return Err(e.into()),
        }
        // The keeper itself holds this lock for its entire serving lifetime.
        // Stale socket files after a power loss are not a reason to spawn.
        match File::open(&self.root)?.try_lock() {
            Err(TryLockError::WouldBlock) => {}
            Ok(()) => return Err("keeper lost; terminal state unknown".into()),
            Err(e) => return Err(e.into()),
        }
        self.start_node()?;
        Ok(Control::open(&path, &self.epoch, self.count)?)
    }

    pub fn epoch(&self) -> &str {
        &self.epoch
    }

    pub fn count(&self) -> usize {
        self.count
    }

    pub fn grow(&mut self) -> Result<usize, String> {
        request(|| {
            let id = self.count;
            if id == MAX_PANES {
                return Err("pane limit reached".into());
            }
            // Compare and append exactly once at the keeper. If the reply or
            // initialization is lost, the old count fails the next inventory
            // check; never replay this request or adopt an unassigned shell.
            let mut c = self.control()?;
            c.expect(
                &format!("grow-v1 {} {id}", self.epoch),
                &format!("grown {} {id}", self.epoch),
            )?;
            self.initialize_pane(c, id, false)?;
            self.count += 1;
            Ok(id)
        })
    }

    pub fn read(&mut self, id: usize) -> Result<Value, String> {
        request(|| {
            let mut c = self.control()?;
            let parked = *c.parked[..self.count].get(id).ok_or("no such pane")?;
            let f = c.join(id, &self.epoch)?;
            let mut view = json!({"id":id,"shell":f.shell,"parked":parked,"offset":f.offset,
                "writer":f.writer,"cols":f.cols,"rows":f.rows});
            view["text"] = Value::String(f.text()?);
            Ok(view)
        })
    }

    pub fn line(&mut self, id: usize, text: &str) -> Result<(), String> {
        request(|| {
            let mut c = self.control()?;
            let writer = c.join(id, &self.epoch)?.writer;
            c.line(writer, text)
        })
    }

    pub fn park(&mut self, id: usize, parked: bool) -> Result<(), String> {
        request(|| {
            let mut c = self.control()?;
            c.join(id, &self.epoch)?;
            if parked {
                c.expect("park", "parked")
            } else {
                c.expect("resume", "live")
            }
        })
    }

    pub fn resize(&mut self, id: usize, cols: u16, rows: u16) -> Result<(), String> {
        request(|| {
            let mut c = self.control()?;
            let size = c.join(id, &self.epoch)?.size;
            let grant = c.grant("size", size)?;
            c.expect(&format!("resize {grant} {cols} {rows}"), "resized")
        })
    }

    pub fn freeze(&mut self, id: usize) -> Result<Value, String> {
        request(|| {
            let mut c = self.control()?;
            c.join(id, &self.epoch)?;
            c.freeze()
        })
    }

    pub fn stop(&mut self) -> Result<(), String> {
        request(|| {
            self.control()?
                .expect(&format!("stop-v1 {}", self.epoch), "stopped")
        })
    }
}
