//! The only thread allowed to parse, resize or write one terminal. Clients
//! block on their own connection, never on this owner's output path.
use crate::pty::Pty;
use gentrix_core::Control;
use gentrix_protocol::*;
use gentrix_terminal::Terminal;
use std::{
    fs::File,
    io::{self, Read, Write},
    os::{
        fd::{AsRawFd, FromRawFd},
        unix::{net::UnixStream, process::ExitStatusExt},
    },
    sync::{Arc, Condvar, Mutex, mpsc},
    thread,
    time::Duration,
};

#[derive(Default)]
struct Progress {
    frame: Revision,
    done: bool,
}
type Watch = (Mutex<Progress>, Condvar);
pub struct Job {
    pub target: Target,
    tx: mpsc::SyncSender<Command>,
    wake: UnixStream,
    done: Arc<Watch>,
}
struct Command {
    action: Action,
    bytes: Vec<u8>,
    reply: mpsc::Sender<Outcome>,
}
impl Job {
    pub fn start(target: Target, launch: Launch) -> io::Result<Self> {
        let (wake, reader) = UnixStream::pair()?;
        wake.set_nonblocking(true)?;
        reader.set_nonblocking(true)?;
        let (tx, rx) = mpsc::sync_channel(64);
        let (ready, started) = mpsc::channel();
        let done = Arc::new((Mutex::new(Progress::default()), Condvar::new()));
        let notify = done.clone();
        thread::Builder::new()
            .name("pty-owner".into())
            .spawn(move || {
                let mut owner = match Owner::new(target, launch) {
                    Ok(owner) => owner,
                    Err(e) => {
                        let _ = ready.send(Err(e));
                        return;
                    }
                };
                if ready.send(Ok(())).is_ok() {
                    let _ = owner.run(reader, rx, &notify);
                }
            })?;
        started
            .recv()
            .map_err(|_| io::Error::other("owner stopped during launch"))??;
        Ok(Self {
            target,
            tx,
            wake,
            done,
        })
    }
    pub fn request(&self, action: Action, bytes: Vec<u8>) -> Result<Outcome, Refusal> {
        let (millis, after) = match action {
            Action::Wait { millis, .. } => (millis, None),
            Action::Watch { after, .. } => (5000, Some(after)),
            _ => (0, None),
        };
        if millis > 5000 {
            return Err(Refusal::Invalid);
        }
        if millis != 0 {
            let (lock, changed) = &*self.done;
            let progress = lock.lock().unwrap();
            let (progress, wait) = changed
                .wait_timeout_while(progress, Duration::from_millis(millis.into()), |p| {
                    !p.done && after.is_none_or(|frame| frame == p.frame)
                })
                .unwrap();
            if let Some(frame) = after {
                if frame > progress.frame {
                    return Err(Refusal::Gap);
                }
                if wait.timed_out() {
                    return Ok(Outcome::Unchanged {});
                }
            }
        }
        let (reply, rx) = mpsc::channel();
        self.tx
            .try_send(Command {
                action,
                bytes,
                reply,
            })
            .map_err(|e| match e {
                mpsc::TrySendError::Full(_) => Refusal::Busy,
                _ => Refusal::Offline,
            })?;
        match (&self.wake).write(&[1]) {
            Ok(_) => (),
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => (),
            Err(_) => return Err(Refusal::Unknown),
        }
        rx.recv().map_err(|_| Refusal::Unknown)
    }
}

struct Owner {
    target: Target,
    pty: Pty,
    terminal: Terminal,
    pidfd: Option<File>,
    control: Control,
    size: Size,
    frame: Revision,
    exit: Option<i32>,
    eof: bool,
    replies: Vec<u8>,
    reply_gap: bool,
}
impl Owner {
    fn new(target: Target, launch: Launch) -> io::Result<Self> {
        let size = launch.size;
        let terminal = Terminal::new(size.cols, size.rows)?;
        let pty = Pty::spawn(
            &launch.program,
            &launch.args,
            launch.cwd.as_ref(),
            size.cols,
            size.rows,
        )?;
        // SAFETY: the owned, unreaped child cannot have its PID reused.
        let fd = unsafe { libc::syscall(libc::SYS_pidfd_open, pty.pid(), 0u32) } as i32;
        if fd < 0 {
            return Err(io::Error::last_os_error());
        }
        // SAFETY: pidfd_open returned a new owned descriptor.
        let pidfd = Some(unsafe { File::from_raw_fd(fd) });
        Ok(Self {
            target,
            pty,
            terminal,
            pidfd,
            control: Control::new(target, Resource::Terminal),
            size,
            frame: Revision(0),
            exit: None,
            eof: false,
            replies: Vec::new(),
            reply_gap: false,
        })
    }
    fn status(&self) -> Status {
        Status {
            target: self.target,
            size: self.size,
            grants: self.control.grants(),
            pid: self.pty.pid(),
            foreground: self.pty.foreground().ok(),
            exit: self.exit,
            eof: self.eof,
            frame: self.frame,
            reply_gap: self.reply_gap,
        }
    }
    fn run(
        &mut self,
        mut wake: UnixStream,
        rx: mpsc::Receiver<Command>,
        done: &Watch,
    ) -> io::Result<()> {
        let mut buf = [0; 16384];
        loop {
            let mut fds = [
                libc::pollfd {
                    fd: wake.as_raw_fd(),
                    events: libc::POLLIN,
                    revents: 0,
                },
                libc::pollfd {
                    fd: self.pty.as_raw_fd(),
                    events: libc::POLLIN
                        | if self.replies.is_empty() {
                            0
                        } else {
                            libc::POLLOUT
                        },
                    revents: 0,
                },
                libc::pollfd {
                    fd: self.pidfd.as_ref().map_or(-1, AsRawFd::as_raw_fd),
                    events: libc::POLLIN,
                    revents: 0,
                },
            ];
            // SAFETY: fds contains exactly the advertised number of live entries.
            if unsafe { libc::poll(fds.as_mut_ptr(), fds.len() as _, -1) } < 0 {
                let e = io::Error::last_os_error();
                if e.kind() == io::ErrorKind::Interrupted {
                    continue;
                }
                return Err(e);
            }
            if fds[2].revents != 0
                && let Some(exit) = self.pty.try_wait()?
            {
                self.exit = Some(
                    exit.code()
                        .unwrap_or_else(|| -exit.signal().unwrap_or_default()),
                );
                self.pidfd = None;
            }
            if fds[1].revents != 0 {
                self.drain(&mut buf)?;
                self.flush_replies()?;
            }
            if fds[0].revents != 0 {
                let mut signals = [0; 64];
                let n = wake.read(&mut signals)?;
                if n == 0 {
                    return Ok(());
                }
                for _ in 0..n {
                    let Ok(cmd) = rx.try_recv() else { break };
                    let result = self
                        .apply(cmd.action, &cmd.bytes)
                        .unwrap_or_else(Outcome::Refused);
                    let _ = cmd.reply.send(result);
                }
            }
            let mut progress = done.0.lock().unwrap();
            if progress.frame != self.frame || (!progress.done && self.eof && self.exit.is_some()) {
                progress.frame = self.frame;
                progress.done = self.eof && self.exit.is_some();
                done.1.notify_all();
            }
        }
    }
    fn drain(&mut self, buf: &mut [u8]) -> io::Result<()> {
        for _ in 0..4 {
            match self.pty.read(buf) {
                Ok(0) => {
                    self.eof = true;
                    self.pty.hangup()?;
                    self.replies.clear();
                    break;
                }
                Ok(n) => {
                    // The parser consumed the entire fragment even when its reply
                    // outbox filled. Mark the gap; never kill or re-feed the job.
                    if let Err(e) = self.terminal.feed(&buf[..n]) {
                        if e.kind() != io::ErrorKind::StorageFull {
                            return Err(e);
                        }
                        self.reply_gap = true;
                    }
                    self.frame.0 += 1;
                    self.flush_replies()?;
                }
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => break,
                Err(e) => return Err(e),
            }
        }
        Ok(())
    }
    fn flush_replies(&mut self) -> io::Result<()> {
        let replies = self.terminal.take_replies();
        if self.replies.len() + replies.len() > 65536 {
            self.reply_gap = true;
        } else {
            self.replies.extend(replies);
        }
        while !self.replies.is_empty() {
            match self.pty.write(&self.replies) {
                Ok(0) => break,
                Ok(n) => {
                    self.replies.drain(..n);
                }
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => break,
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                Err(e) if e.raw_os_error() == Some(libc::EIO) => {
                    self.replies.clear();
                    break;
                }
                Err(e) => return Err(e),
            }
        }
        Ok(())
    }
    fn apply(&mut self, action: Action, bytes: &[u8]) -> Result<Outcome, Refusal> {
        match action {
            Action::Attach { target } => {
                let view =
                    ViewId::new(gentrix_local::nonce().map_err(|_| Refusal::Offline)?).unwrap();
                let grants = self.control.attach(target, view)?;
                Ok(Outcome::Attached { view, grants })
            }
            Action::Detach { view } => {
                self.control.detach(view);
                Ok(Outcome::Accepted {})
            }
            Action::Wait { .. } => Ok(Outcome::Status(self.status())),
            Action::Capture { .. } | Action::Watch { .. } => {
                let (text, cursor, cursor_utf16) =
                    self.terminal.projection().map_err(|_| Refusal::Offline)?;
                Ok(Outcome::Snapshot {
                    frame: self.frame,
                    text,
                    cursor: cursor.visible.then_some((cursor.x, cursor.y)),
                    cursor_utf16,
                    finished: self.eof && self.exit.is_some(),
                })
            }
            Action::Release {
                view,
                right,
                expected,
            } => self
                .control
                .change(view, right, expected, false)
                .map(Outcome::Granted),
            _ if self.eof => Err(Refusal::Exited),
            Action::Grant {
                view,
                right,
                expected,
            } => self
                .control
                .change(view, right, expected, true)
                .map(Outcome::Granted),
            Action::Resize {
                view,
                generation,
                size,
            } => {
                self.control.check(view, Right::Size, generation)?;
                size.validate()?;
                if size != self.size {
                    self.pty
                        .resize(size.cols, size.rows)
                        .map_err(|_| Refusal::Offline)?;
                    if self.terminal.resize(size.cols, size.rows).is_err() {
                        self.pty
                            .resize(self.size.cols, self.size.rows)
                            .map_err(|_| Refusal::Unknown)?;
                        return Err(Refusal::Exhausted);
                    }
                    self.size = size;
                    self.frame.0 += 1;
                    self.flush_replies().map_err(|_| Refusal::Unknown)?;
                }
                Ok(Outcome::Status(self.status()))
            }
            Action::Input(input) => {
                if !self.replies.is_empty() {
                    return Err(Refusal::Busy);
                }
                self.control.begin(&input)?;
                // A short write is a receipt, not permission to resend the whole gesture.
                let result = self.pty.write(bytes);
                self.control.written();
                match result {
                    Ok(n) => Ok(Outcome::Written { bytes: n as u32 }),
                    Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                        Ok(Outcome::Written { bytes: 0 })
                    }
                    Err(_) => Err(Refusal::Unknown),
                }
            }
            _ => Err(Refusal::Unsupported),
        }
    }
}
