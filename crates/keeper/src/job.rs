//! The only thread allowed to parse, resize or write one terminal. Clients
//! block on their own connection, never on this owner's output path.
mod evidence;
pub(super) mod managed;
mod mouse;
mod reading;
mod reporter;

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
    sync::{Arc, Mutex, RwLock, Weak, mpsc},
    thread,
    time::{Duration, Instant},
};

#[derive(Default)]
struct Progress {
    frame: Revision,
    parsed: Revision,
    bells: Revision,
    exited: bool,
    eof: bool,
    offline: bool,
    followers: crate::edge::Edge,
    output: crate::edge::Edge,
    bell: crate::edge::Edge,
    completion: crate::edge::Edge,
}

impl Progress {
    fn publish(
        &mut self,
        frame: Revision,
        parsed: Revision,
        bells: Revision,
        exited: bool,
        eof: bool,
    ) -> bool {
        let finished = self.exited != exited || self.eof != eof;
        let output = self.frame != frame || self.parsed != parsed || self.eof != eof;
        if self.frame != frame || (finished && exited && eof) {
            self.followers.notify();
        }
        if output {
            self.output.notify();
        }
        // Ordinary output, resizes and repaints cannot satisfy a bell wait.
        if self.bells != bells || self.eof != eof {
            self.bell.notify();
        }
        // A noisy PTY must not wake every process-exit waiter on each frame.
        if finished {
            self.completion.notify();
        }
        self.frame = frame;
        self.parsed = parsed;
        self.bells = bells;
        self.exited = exited;
        self.eof = eof;
        output || finished
    }

    fn disconnect(&mut self) {
        self.offline = true;
        self.followers.notify();
        self.output.notify();
        self.bell.notify();
        self.completion.notify();
    }

    fn listen(&mut self, after: Revision) -> Result<Option<Arc<File>>, Refusal> {
        if self.offline {
            return Err(Refusal::Offline);
        }
        if self.frame != after || self.eof && self.exited {
            return Ok(None);
        }
        self.followers.listen().map(Some)
    }

    fn waiting(&self, action: &Action) -> bool {
        match action {
            Action::WaitExit { .. } => !self.exited,
            Action::WaitOutput { after, .. } => {
                !self.eof
                    && match after {
                        Some(OutputMark::Parsed(n)) => self.parsed == *n,
                        Some(OutputMark::Frame(n)) => self.frame == *n,
                        Some(OutputMark::Bells(n)) => self.bells == *n,
                        None => false,
                    }
            }
            Action::Wait { .. } => !(self.eof && self.exited),
            Action::Watch { after, .. }
            | Action::Viewport {
                after: Some(after), ..
            } => !(self.eof && self.exited) && self.frame == *after,
            _ => false,
        }
    }
}
type Watch = Mutex<Progress>;
pub struct Job {
    pub target: Target,
    pub task: TaskId,
    pub purpose: Option<String>,
    // Private job metadata, never part of Status, layout or the event feed.
    pub starting: String,
    pub directory: Option<DirectoryIdentity>,
    pub scratch: Option<OperationId>,
    pub parked: RwLock<bool>,
    pid: u32,
    pidfd: Weak<File>,
    // One volatile receipt per physical job, independent of catalog capacity.
    pub emergency: Mutex<Option<EmergencyReceipt>>,
    dispatch: Dispatch,
    done: Arc<Watch>,
}
enum Dispatch {
    Local {
        tx: mpsc::SyncSender<Command>,
        wake: UnixStream,
    },
    Managed(Box<managed::Remote>),
}
enum Reporter {
    Desk(Arc<crate::events::Feed>),
    Remote(mpsc::SyncSender<Option<Program>>),
}
#[derive(serde::Serialize, serde::Deserialize)]
enum Order {
    Client(Action),
    Viewport {
        after: Option<Revision>,
        pixels: bool,
    },
    CheckPark,
    Stop(crate::end::Evidence),
}
struct Command {
    order: Order,
    bytes: Vec<u8>,
    reply: mpsc::Sender<Outcome>,
}
enum Start {
    Local(Option<String>),
    Managed(Pty),
}

impl Job {
    pub fn start(
        target: Target,
        task: TaskId,
        launch: Launch,
        feed: Option<Arc<crate::events::Feed>>,
        version: Option<String>,
    ) -> io::Result<(Self, mpsc::Sender<()>)> {
        Self::local(
            target,
            task,
            launch,
            feed.map(Reporter::Desk),
            Start::Local(version),
        )
    }

    fn local(
        target: Target,
        task: TaskId,
        mut launch: Launch,
        feed: Option<Reporter>,
        prepared: Start,
    ) -> io::Result<(Self, mpsc::Sender<()>)> {
        let purpose = launch.purpose.take();
        let (wake, reader) = UnixStream::pair()?;
        wake.set_nonblocking(true)?;
        reader.set_nonblocking(true)?;
        // One slot per connection, including its final detach. A full set of
        // unrelated readers must not strand a closing writer or size owner.
        let (tx, rx) = mpsc::sync_channel(gentrix_local::CONNECTION_LIMIT);
        let (ready, started) = mpsc::channel();
        let (start, published) = mpsc::channel();
        let done = Arc::new(Watch::default());
        let notify = done.clone();
        thread::Builder::new()
            .name("pty-owner".into())
            .spawn(move || {
                let (mut owner, starting) = match Owner::new(target, task, launch, feed, prepared) {
                    Ok(owner) => owner,
                    Err(e) => {
                        let _ = ready.send(Err(e));
                        return;
                    }
                };
                let leader = (
                    owner.pty.pid(),
                    Arc::downgrade(owner.pidfd.as_ref().unwrap()),
                    starting,
                );
                if ready.send(Ok(leader)).is_ok() && published.recv().is_ok() {
                    let _ = owner.run(reader, rx, &notify);
                    notify.lock().unwrap().disconnect();
                }
            })?;
        let (pid, pidfd, starting) = started
            .recv()
            .map_err(|_| io::Error::other("owner stopped during launch"))??;
        Ok((
            Self {
                target,
                task,
                purpose,
                starting,
                directory: None,
                scratch: None,
                pid,
                pidfd,
                parked: RwLock::new(false),
                emergency: Mutex::new(None),
                dispatch: Dispatch::Local { tx, wake },
                done,
            },
            start,
        ))
    }
    // A monitor must never enqueue requests on a PTY owner. Check before
    // and after reading /proc: a recycled PID cannot satisfy the old pidfd.
    pub(super) fn live_pid(&self) -> Option<u32> {
        let fd = self.pidfd.upgrade()?;
        let mut ready = libc::pollfd {
            fd: fd.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        // SAFETY: one initialized entry and a live descriptor, no waiting.
        (unsafe { libc::poll(&mut ready, 1, 0) } == 0).then_some(self.pid)
    }

    pub(super) fn managed(&self) -> Option<ManagedPlacement> {
        match &self.dispatch {
            Dispatch::Local { .. } => None,
            Dispatch::Managed(remote) => Some(remote.placement),
        }
    }
    pub fn last_emergency(&self) -> Option<ReviewId> {
        self.emergency.lock().unwrap().as_ref().map(|r| r.review)
    }
    pub fn status(&self) -> Result<Status, Refusal> {
        match self.request(
            Action::Wait {
                target: self.target,
                millis: 0,
            },
            Vec::new(),
        )? {
            Outcome::Status(s) => Ok(s),
            _ => Err(Refusal::Offline),
        }
    }
    fn viewport(
        &self,
        channel: &gentrix_local::Channel,
        after: Option<Revision>,
    ) -> Result<Outcome, Refusal> {
        self.submit(
            Order::Viewport {
                after,
                pixels: channel.wants_images(),
            },
            Vec::new(),
        )
    }

    pub fn follow(
        &self,
        channel: &gentrix_local::Channel,
        after: Revision,
    ) -> Result<Outcome, Refusal> {
        loop {
            let wake = self.done.lock().unwrap().listen(after)?;
            if let Some(wake) = wake {
                channel
                    .wait_for_change(&wake)
                    .map_err(|_| Refusal::Offline)?;
            }
            // The owner's previous reply can reach a local client just before
            // progress publication. Only the owner can reject a future frame.
            let cut = self.viewport(channel, Some(after))?;
            if !matches!(&cut, Outcome::Viewport(v) if v.frame == after && !v.finished) {
                return Ok(cut);
            }
        }
    }

    pub fn request(&self, action: Action, bytes: Vec<u8>) -> Result<Outcome, Refusal> {
        let _permit = if matches!(
            action,
            Action::Grant { .. }
                | Action::Input(_)
                | Action::Resize { .. }
                | Action::Maintain { .. }
        ) {
            let parked = self.parked.read().unwrap();
            if *parked {
                return Err(Refusal::Busy);
            }
            Some(parked)
        } else {
            None
        };
        self.submit(Order::Client(action), bytes)
    }

    pub fn wait(
        &self,
        channel: &gentrix_local::Channel,
        action: Action,
    ) -> Result<Outcome, Refusal> {
        let (millis, after) = match action {
            Action::Viewport { after: None, .. } => return self.viewport(channel, None),
            Action::Wait { millis, .. }
            | Action::WaitExit { millis, .. }
            | Action::WaitOutput { millis, .. } => (millis, None),
            Action::Watch { after, .. }
            | Action::Viewport {
                after: Some(after), ..
            } => (5000, Some(after)),
            _ => unreachable!(),
        };
        let wait = crate::edge::Wait::bounded(channel, millis)?;
        if millis != 0 {
            let mut progress = self.done.lock().unwrap();
            while !progress.offline && progress.waiting(&action) && wait.pending() {
                let wake = match action {
                    Action::Wait { .. } | Action::WaitExit { .. } => {
                        progress.completion.listen()?
                    }
                    Action::WaitOutput {
                        after: Some(OutputMark::Bells(_)),
                        ..
                    } => progress.bell.listen()?,
                    Action::WaitOutput { .. } => progress.output.listen()?,
                    _ => progress.followers.listen()?,
                };
                drop(progress);
                wait.sleep(&wake)?;
                progress = self.done.lock().unwrap();
            }
            if progress.offline {
                return Err(Refusal::Offline);
            }
            if let Some(frame) = after {
                if frame > progress.frame {
                    return Err(Refusal::Gap);
                }
                if progress.waiting(&action) {
                    return Ok(Outcome::Unchanged {});
                }
            }
        }
        match action {
            Action::Viewport { after, .. } => self.viewport(channel, after),
            _ => self.submit(Order::Client(action), Vec::new()),
        }
    }

    // Called under the job's exclusive gate. Check both grants and the paste
    // state in one owner turn, without sampling unrelated terminal status.
    pub fn check_park(&self) -> Result<(), Refusal> {
        match self.submit(Order::CheckPark, Vec::new())? {
            Outcome::Accepted {} => Ok(()),
            Outcome::Refused(reason) => Err(reason),
            _ => Err(Refusal::Offline),
        }
    }

    pub fn stop(&self, evidence: crate::end::Evidence) -> StopState {
        match self.submit(Order::Stop(evidence), Vec::new()) {
            Ok(Outcome::Accepted {}) => StopState::Requested,
            Ok(Outcome::Refused(Refusal::Stale | Refusal::Denied)) | Err(Refusal::Busy) => {
                StopState::Blocked
            }
            _ => StopState::Unknown,
        }
    }

    fn submit(&self, order: Order, bytes: Vec<u8>) -> Result<Outcome, Refusal> {
        let (tx, wake) = match &self.dispatch {
            Dispatch::Managed(remote) => return remote.call(order, &bytes),
            Dispatch::Local { tx, wake } => (tx, wake),
        };
        let (reply, rx) = mpsc::channel();
        tx.try_send(Command {
            order,
            bytes,
            reply,
        })
        .map_err(|e| match e {
            mpsc::TrySendError::Full(_) => Refusal::Busy,
            _ => Refusal::Offline,
        })?;
        let mut wake = wake;
        match wake.write(&[1]) {
            Ok(_) => (),
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => (),
            Err(_) => return Err(Refusal::Unknown),
        }
        rx.recv().map_err(|_| Refusal::Unknown)
    }
}

// A short escape sequence is not a completed gesture. Never retry an
// ambiguous write or submit the remaining suffix as a new gesture.
fn write_gesture(pty: &mut Pty, encoded: &[u8]) -> Result<(), Refusal> {
    if encoded.is_empty() {
        return Ok(());
    }
    match pty.write(encoded) {
        Ok(n) if n == encoded.len() => Ok(()),
        Err(e) if e.kind() == io::ErrorKind::WouldBlock => Err(Refusal::Busy),
        _ => Err(Refusal::Unknown),
    }
}

// The parent holds the original child unreaped until both the terminal
// owner and, for managed tasks, the desk have pinned the process.
fn pid_handle(pid: u32) -> io::Result<Arc<File>> {
    // SAFETY: pidfd_open takes a numeric PID and a flags word.
    let fd = unsafe { libc::syscall(libc::SYS_pidfd_open, pid, 0u32) } as i32;
    if fd < 0 {
        return Err(io::Error::last_os_error());
    }
    // SAFETY: pidfd_open returned a new owned descriptor.
    Ok(Arc::new(unsafe { File::from_raw_fd(fd) }))
}

struct Owner {
    target: Target,
    feed: Option<Reporter>,
    pty: Pty,
    terminal: Terminal,
    report_group: Option<i32>,
    reporter: reporter::Ledger,
    projection: crate::viewport::Projection,
    pointer: mouse::Pointer,
    paste: crate::paste::Paste,
    pidfd: Option<Arc<File>>,
    control: Control,
    size: Size,
    cell_pixels: Option<CellPixels>,
    frame: Revision,
    sync_until: Option<Instant>,
    exit: Option<i32>,
    eof: bool,
    replies: Vec<u8>,
    reply_gap: bool,
}
impl Owner {
    fn new(
        target: Target,
        task: TaskId,
        launch: Launch,
        feed: Option<Reporter>,
        prepared: Start,
    ) -> io::Result<(Self, String)> {
        let size = launch.size;
        let cell_pixels = launch.cell_pixels;
        let terminal = Terminal::with_cell_pixels(
            size.cols,
            size.rows,
            cell_pixels.map(|cell| (cell.width, cell.height)),
        )?;
        let pty = match prepared {
            Start::Managed(pty) => pty,
            Start::Local(version) => Pty::spawn(
                &launch.program,
                &launch.args,
                launch.cwd.as_ref(),
                task,
                size,
                cell_pixels,
                version.as_deref(),
            )?,
        };
        let pidfd = Some(pid_handle(pty.pid())?);
        let owner = Self {
            target,
            feed,
            pty,
            terminal,
            report_group: None,
            reporter: reporter::Ledger::default(),
            projection: crate::viewport::Projection::default(),
            pointer: mouse::Pointer::default(),
            paste: crate::paste::Paste::default(),
            pidfd,
            control: Control::new(target, Resource::Terminal),
            size,
            cell_pixels,
            frame: Revision(0),
            sync_until: None,
            exit: None,
            eof: false,
            replies: Vec::new(),
            reply_gap: false,
        };
        Ok((owner, launch.cwd))
    }
    fn lifecycle(&self) {
        let program = Program {
            target: self.target,
            size: self.size,
            exit: self.exit,
            eof: self.eof,
            owner_loss: None,
            workload_oom: None,
        };
        match &self.feed {
            Some(Reporter::Desk(feed)) => feed.program(program),
            Some(Reporter::Remote(tx)) => {
                let _ = tx.send(Some(program));
            }
            None => (),
        }
    }
    fn status(&mut self) -> Status {
        let foreground = self.pty.foreground().ok();
        self.observe_report_group(foreground);
        Status {
            target: self.target,
            size: self.size,
            grants: self.control.grants(),
            pid: self.pty.pid(),
            foreground,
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
        let mut deferred = Vec::new();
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
                        | if self.replies.is_empty() && !self.paste.busy() {
                            0
                        } else {
                            libc::POLLOUT
                        },
                    revents: 0,
                },
                libc::pollfd {
                    fd: self.pidfd.as_deref().map_or(-1, AsRawFd::as_raw_fd),
                    events: libc::POLLIN,
                    revents: 0,
                },
                libc::pollfd {
                    fd: self.projection.pressure_fd(),
                    events: libc::POLLIN,
                    revents: 0,
                },
            ];
            let deadline = self
                .sync_until
                .into_iter()
                .chain(self.paste.deadline())
                .chain(self.projection.deadline())
                .min();
            let timeout = deadline.map_or(-1, |end| {
                end.saturating_duration_since(Instant::now()).as_millis() as i32 + 1
            });
            // SAFETY: fds contains exactly the advertised number of live entries.
            if unsafe { libc::poll(fds.as_mut_ptr(), fds.len() as _, timeout) } < 0 {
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
                self.terminal.end_reports();
                self.reporter.release(ReporterRelease::Ended);
                self.lifecycle();
            }
            if fds[1].revents != 0 {
                self.drain(&mut buf)?;
                self.flush_replies()?;
            }
            self.paste
                .flush(&mut self.pty, &mut self.terminal, self.eof);
            if deadline.is_some() {
                self.projection.expire(Instant::now(), fds[3].revents != 0);
            }
            if self.sync_until.is_some_and(|end| Instant::now() >= end) {
                self.sync_until = None;
                self.frame.0 += 1;
            }
            if fds[0].revents != 0 {
                let mut signals = [0; 64];
                let n = wake.read(&mut signals)?;
                if n == 0 {
                    return Ok(());
                }
                for _ in 0..n {
                    let Ok(cmd) = rx.try_recv() else { break };
                    if self.sync_until.is_some()
                        && matches!(
                            cmd.order,
                            Order::Viewport { .. }
                                | Order::Client(
                                    Action::Capture { .. }
                                        | Action::Watch { .. }
                                        | Action::Retention { .. }
                                        | Action::History { .. }
                                        | Action::Marked { .. }
                                        | Action::Link(_)
                                        | Action::Reports { .. }
                                        | Action::ReportTimeline { .. }
                                        | Action::ProgramEvidence { .. }
                                        | Action::Reporter { .. }
                                        | Action::Report { .. }
                                        | Action::BlockedReports { .. }
                                )
                        )
                    {
                        deferred.push(cmd);
                    } else {
                        self.respond(cmd);
                    }
                }
            }
            if self.sync_until.is_none() {
                for cmd in deferred.drain(..) {
                    self.respond(cmd);
                }
            }
            let changed = done.lock().unwrap().publish(
                self.frame,
                self.projection.parsed,
                Revision(self.terminal.bells()),
                self.exit.is_some(),
                self.eof,
            );
            if changed && let Some(Reporter::Remote(tx)) = &self.feed {
                // A queued notice will read the latest counters. Never
                // wait for a viewer to consume a frame to drain the PTY.
                let _ = tx.try_send(None);
            }
        }
    }
    fn respond(&mut self, cmd: Command) {
        if let Order::Client(Action::Input(input)) = &cmd.order
            && !matches!(
                input.kind,
                InputKind::Bytes | InputKind::Key | InputKind::Mouse
            )
        {
            if self.eof
                || self.paste.blocked()
                || !self.replies.is_empty()
                || self.pointer.held.is_some()
            {
                let _ = cmd.reply.send(Outcome::Refused(if self.eof {
                    Refusal::Exited
                } else {
                    Refusal::Busy
                }));
            } else {
                self.paste.accept(
                    &mut self.control,
                    &self.terminal,
                    *input,
                    cmd.bytes,
                    cmd.reply,
                );
            }
            return;
        }
        let result = match cmd.order {
            Order::Client(action) => self.apply(action, &cmd.bytes),
            Order::Viewport { after, pixels } => {
                let status = self.status();
                self.projection.render(
                    &self.terminal,
                    status,
                    after,
                    self.mouse_route(),
                    self.pty.canonical_echo(),
                    pixels,
                )
            }
            Order::CheckPark => {
                let grants = self.control.grants();
                if grants.writer.owner.is_some()
                    || grants.size.owner.is_some()
                    || self.paste.pending()
                    || self.paste.blocked()
                {
                    Err(Refusal::Conflict)
                } else {
                    Ok(Outcome::Accepted {})
                }
            }
            Order::Stop(evidence) => self.stop(evidence),
        }
        .unwrap_or_else(Outcome::Refused);
        let _ = cmd.reply.send(result);
    }

    fn stop(&mut self, expected: crate::end::Evidence) -> Result<Outcome, Refusal> {
        if self.sync_until.is_some()
            || !self.replies.is_empty()
            || crate::end::Evidence::observe(self.status())? != expected
        {
            return Err(Refusal::Stale);
        }
        let fd = self.pidfd.as_ref().ok_or(Refusal::Stale)?;
        // SAFETY: signal only our original pidfd, never a numeric PID or
        // mutable foreground group. Continue parsing and waiting on success.
        if unsafe {
            libc::syscall(
                libc::SYS_pidfd_send_signal,
                fd.as_raw_fd(),
                libc::SIGTERM,
                std::ptr::null::<libc::siginfo_t>(),
                0u32,
            )
        } < 0
        {
            return Err(Refusal::Denied);
        }
        Ok(Outcome::Accepted {})
    }

    // A client can request a new cut mid-update. Wait for DEC 2026 release
    // without holding back the parser, terminal replies or input. Bound broken
    // applications that never release synchronized output.
    fn advance(&mut self) -> io::Result<()> {
        if !self.eof && self.terminal.synchronized()? {
            self.sync_until
                .get_or_insert_with(|| Instant::now() + Duration::from_millis(150));
        } else {
            self.sync_until = None;
            self.frame.0 += 1;
        }
        Ok(())
    }
    // A positive TIOCGPGRP change is a boundary, not attribution. A
    // missing observation cannot release a report or replace its baseline.
    fn observe_report_group(&mut self, foreground: Option<i32>) {
        self.reporter.observe(foreground);
        if !self.terminal.has_transient_reports() {
            self.report_group = None;
        } else if let Some(group) = foreground {
            if self.report_group.is_some_and(|last| group != last) {
                self.terminal.release_foreground_reports();
                self.report_group = None;
            } else {
                self.report_group = Some(group);
            }
        }
    }

    fn check_report_group(&mut self) {
        if self.terminal.has_transient_reports() || self.reporter.active() {
            self.observe_report_group(self.pty.foreground().ok());
        } else {
            self.report_group = None;
        }
    }

    fn drain(&mut self, buf: &mut [u8]) -> io::Result<()> {
        for _ in 0..4 {
            match self.pty.read(buf) {
                Ok(0) => {
                    self.eof = true;
                    self.terminal.end_reports();
                    self.reporter.release(ReporterRelease::Ended);
                    self.lifecycle();
                    self.advance()?;
                    self.pty.hangup()?;
                    self.replies.clear();
                    break;
                }
                Ok(n) => {
                    // Retire old claims *before* parsing any replacement. No
                    // additional ioctl on the ordinary non-reporting path.
                    if self.report_group.is_some() || self.reporter.active() {
                        self.check_report_group();
                    }
                    let prompts = self.terminal.report_prompts();
                    // The parser consumed the entire fragment even when its reply
                    // outbox filled. Mark the gap; never kill or re-feed the job.
                    if let Err(e) = self.terminal.feed(&buf[..n]) {
                        if e.kind() != io::ErrorKind::StorageFull {
                            return Err(e);
                        }
                        self.reply_gap = true;
                    }
                    if self.terminal.report_prompts() != prompts {
                        self.reporter.release(ReporterRelease::Prompt);
                    }
                    if self.report_group.is_none() && self.terminal.has_transient_reports() {
                        self.check_report_group();
                    }
                    self.sync_mouse(false);
                    self.projection.parsed.0 += n as u64;
                    self.advance()?;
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
        if self.paste.busy() {
            return Ok(());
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
    fn write_key(&mut self, key: KeyEvent<'_>) -> Result<Outcome, Refusal> {
        let mut out = [0; 512];
        let (encoded, release) = self
            .terminal
            .key(key.code, key.action, key.mods, key.text, &mut out)
            .map_err(|_| Refusal::Exhausted)?;
        write_gesture(&mut self.pty, encoded)?;
        Ok(Outcome::Keyed {
            bytes: encoded.len() as u32,
            release,
        })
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
                let mut result = Ok(());
                if self.control.grants().writer.owner == Some(view) {
                    self.paste.discard();
                    if !self.eof {
                        result = self.release_mouse();
                    }
                }
                self.control.detach(view);
                result.map(|()| Outcome::Accepted {})
            }
            Action::Wait { .. } | Action::WaitExit { .. } => Ok(Outcome::Status(self.status())),
            Action::WaitOutput { after, .. } => {
                let parsed = self.projection.parsed;
                if match after {
                    Some(OutputMark::Parsed(n)) => n > parsed,
                    Some(OutputMark::Frame(n)) => n > self.frame,
                    Some(OutputMark::Bells(n)) => n.0 > self.terminal.bells(),
                    None => false,
                } {
                    return Err(Refusal::Gap);
                }
                Ok(Outcome::Output(OutputProgress {
                    target: self.target,
                    parsed,
                    frame: self.frame,
                    eof: self.eof,
                    bells: matches!(after, Some(OutputMark::Bells(_)))
                        .then(|| Revision(self.terminal.bells())),
                }))
            }
            Action::Controls { .. } => Ok(Outcome::Controls(TerminalControls {
                target: self.target,
                size: self.size,
                grants: self.control.grants(),
                eof: self.eof,
                paste: self.paste.status(),
                modes: self.terminal.input_modes().map_err(|_| Refusal::Offline)?,
            })),
            Action::PasteStatus { .. } => Ok(Outcome::PasteState(self.paste.status())),
            Action::AcknowledgePaste { generation, .. } => {
                if self.control.grants().writer.owner.is_some() {
                    return Err(Refusal::Busy);
                }
                self.paste.acknowledge(generation)
            }
            Action::Reporter { .. } => Ok(self.reporter_history()),
            Action::ProgramEvidence { screen, .. } => self.evidence(screen),
            Action::Report { pid, update } => self.report(pid, *update),
            Action::ReportTimeline { .. } => {
                self.check_report_group();
                let (steps, evicted) = self.terminal.report_timeline();
                Ok(Outcome::ReportTimeline(Box::new(ReportTimeline {
                    target: self.target,
                    frame: self.frame,
                    exit: self.exit,
                    eof: self.eof,
                    evicted,
                    steps,
                })))
            }
            Action::BlockedReports { .. } => {
                self.check_report_group();
                let (count, newest_age_ms, evicted) = self.terminal.blocked_reports();
                Ok(Outcome::BlockedReports(BlockedReports {
                    target: self.target,
                    frame: self.frame,
                    count,
                    newest_age_ms,
                    evicted,
                }))
            }
            Action::Reports { .. } => {
                self.check_report_group();
                let (osc7501, evicted) = self.terminal.reports();
                Ok(Outcome::Reports(Box::new(ProgramReports {
                    target: self.target,
                    frame: self.frame,
                    exit: self.exit,
                    eof: self.eof,
                    osc7501,
                    evicted,
                })))
            }
            Action::Link(cell) => self.link(cell),
            Action::Marked {
                frame,
                scope,
                styled,
                ..
            } => self.marked(frame, scope, styled),
            Action::History {
                frame,
                start,
                count,
                styled,
                ..
            } => self.history(frame, start, count, styled),
            Action::Retention { .. } => {
                self.projection
                    .retention(&self.terminal, self.target, self.frame, self.reply_gap)
            }
            Action::ReleaseCache(pin) => self.projection.release(pin),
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
            Action::Grant {
                right: Right::Write,
                ..
            }
            | Action::Release {
                right: Right::Write,
                ..
            }
            | Action::Input(_)
            | Action::Maintain { .. }
                if self.paste.blocked() =>
            {
                Err(Refusal::Busy)
            }
            Action::Release {
                view,
                right,
                expected,
            } => {
                if right == Right::Write && !self.eof {
                    self.control.check(view, right, expected)?;
                    self.release_mouse()?;
                }
                self.control
                    .change(view, right, expected, false)
                    .map(Outcome::Granted)
            }
            _ if self.eof => Err(Refusal::Exited),
            Action::Grant {
                view,
                right,
                expected,
            } => self
                .control
                .change(view, right, expected, true)
                .map(Outcome::Granted),
            Action::Maintain {
                target,
                view,
                generation,
                frame,
                operation,
            } => {
                self.control.check(view, Right::Write, generation)?;
                // The published frame can lag the parser during DEC 2026.
                if target != self.target || frame != self.frame || self.sync_until.is_some() {
                    return Err(Refusal::Stale);
                }
                if self.exit.is_some() {
                    return Err(Refusal::Exited);
                }
                if self.paste.pending() || self.pointer.held.is_some() || !self.replies.is_empty() {
                    return Err(Refusal::Busy);
                }
                let next = frame.next()?;
                match operation {
                    Maintenance::Clear => self.terminal.clear_view(),
                    Maintenance::ClearAbovePrompt => self.terminal.clear_above_prompt(),
                    Maintenance::Purge => self.terminal.purge_history(),
                    Maintenance::Reset => self.terminal.reset(),
                }
                .map_err(|e| match e.kind() {
                    io::ErrorKind::WouldBlock => Refusal::Busy,
                    io::ErrorKind::Unsupported => Refusal::Unsupported,
                    io::ErrorKind::OutOfMemory => Refusal::Exhausted,
                    _ => Refusal::Unknown,
                })?;
                // Expire every prior cut even for a history-only change.
                // Neither parsed PTY bytes nor geometry have advanced.
                self.frame = next;
                if operation == Maintenance::Reset {
                    self.reporter.reset();
                }
                self.sync_mouse(operation == Maintenance::Reset);
                Ok(Outcome::Status(self.status()))
            }
            Action::Resize {
                view,
                generation,
                size,
            } => {
                self.control.check(view, Right::Size, generation)?;
                size.validate()?;
                if size != self.size {
                    self.release_mouse()?;
                    self.pty.resize(size, self.cell_pixels).map_err(|e| {
                        if e.kind() == io::ErrorKind::InvalidInput {
                            Refusal::Invalid
                        } else {
                            Refusal::Offline
                        }
                    })?;
                    if self.terminal.resize(size.cols, size.rows).is_err() {
                        self.pty
                            .resize(self.size, self.cell_pixels)
                            .map_err(|_| Refusal::Unknown)?;
                        return Err(Refusal::Exhausted);
                    }
                    self.size = size;
                    self.lifecycle();
                    self.projection.geometry.0 += 1;
                    self.sync_mouse(true);
                    self.advance().map_err(|_| Refusal::Unknown)?;
                    self.flush_replies().map_err(|_| Refusal::Unknown)?;
                }
                Ok(Outcome::Status(self.status()))
            }
            Action::Input(input) => {
                if !self.replies.is_empty() {
                    return Err(Refusal::Busy);
                }
                if input.kind == InputKind::Mouse {
                    let event = MouseEvent::parse(bytes)?;
                    self.control.begin(&input)?;
                    let result = self.write_mouse(event);
                    self.control.written();
                    return result;
                }
                if input.kind == InputKind::Key {
                    let key = KeyEvent::parse(bytes)?;
                    self.control.begin(&input)?;
                    let result = self.write_key(key);
                    self.control.written();
                    return result;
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
