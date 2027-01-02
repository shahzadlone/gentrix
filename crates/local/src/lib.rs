//! Linux user-local endpoints and bounded synchronous exchanges.
use gentrix_protocol::*;
use serde::{Serialize, de::DeserializeOwned};
use sha2::{Digest, Sha256};
use std::{
    env,
    ffi::CStr,
    fs::{self, DirBuilder, File, OpenOptions},
    io::{self, Read, Write},
    os::{
        fd::{AsRawFd, BorrowedFd, FromRawFd},
        unix::{
            fs::{DirBuilderExt, FileTypeExt, MetadataExt, OpenOptionsExt},
            net::{UnixListener, UnixStream},
            process::CommandExt,
        },
    },
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::{
        Arc,
        atomic::{AtomicUsize, Ordering},
    },
    thread,
    time::{Duration, Instant},
};

/// Resolve a relative path within one pinned mount, without following links.
pub fn open_at(root: &File, path: &CStr, flags: i32, mode: u64) -> io::Result<File> {
    resolve_at(
        root.as_raw_fd(),
        path,
        flags,
        mode,
        libc::RESOLVE_BENEATH | libc::RESOLVE_NO_XDEV,
    )
}

/// Pin a user-selected absolute location, including on another mount. No
/// component can be a link. Callers check ownership and type before reading.
pub fn pin_absolute(path: &CStr) -> io::Result<File> {
    if !path.to_bytes().starts_with(b"/") {
        return Err(io::ErrorKind::InvalidInput.into());
    }
    resolve_at(libc::AT_FDCWD, path, libc::O_PATH, 0, 0)
}

fn resolve_at(dir: i32, path: &CStr, flags: i32, mode: u64, constraints: u64) -> io::Result<File> {
    // SAFETY: open_how consists of integer fields. Unused fields must be zero.
    let mut how: libc::open_how = unsafe { std::mem::zeroed() };
    how.flags = (flags | libc::O_CLOEXEC) as u64;
    how.mode = mode;
    how.resolve = constraints | libc::RESOLVE_NO_SYMLINKS;
    // SAFETY: the descriptor and NUL-terminated path live through the syscall.
    let fd = unsafe {
        libc::syscall(
            libc::SYS_openat2,
            dir,
            path.as_ptr(),
            &how,
            size_of_val(&how),
        )
    };
    if fd < 0 {
        return Err(io::Error::last_os_error());
    }
    // SAFETY: successful openat2 transferred a new descriptor to this call.
    Ok(unsafe { File::from_raw_fd(fd as i32) })
}

pub fn nonce() -> io::Result<u128> {
    let mut bytes = [0; 16];
    let mut random = File::open("/dev/urandom")?;
    loop {
        random.read_exact(&mut bytes)?;
        let n = u128::from_ne_bytes(bytes);
        if n != 0 {
            return Ok(n);
        }
    }
}
/// Stable across review, publication and receipt validation. Gents history
/// links grant no session- or terminal-side capabilities.
pub fn history_binding(link: &GentsLink) -> [u8; 32] {
    let mut hash = Sha256::new();
    hash.update(b"gentrix.v1.gents.link\0");
    serde_json::to_writer(&mut hash, link).unwrap();
    hash.finalize().into()
}

/// Keep the original open digest stable across upgrades. New effects include
/// their action tag and all preconditions, never the request's connection ID.
pub fn digest(action: &Action) -> [u8; 32] {
    let mut h = Sha256::new();
    match action {
        Action::Open(launch) => {
            h.update(b"gentrix.v1.open\0");
            h.update(serde_json::to_vec(launch).unwrap());
        }
        _ => {
            h.update(b"gentrix.v1.action\0");
            h.update(serde_json::to_vec(action).unwrap());
        }
    }
    h.finalize().into()
}
fn uid() -> u32 {
    // SAFETY: geteuid has no arguments or failure case on Linux.
    unsafe { libc::geteuid() }
}
pub fn private_dir(path: &Path) -> io::Result<()> {
    if !path.is_absolute() {
        return Err(io::Error::other("expected absolute path"));
    }
    let meta = match path.symlink_metadata() {
        Ok(meta) => meta,
        Err(e) if e.kind() == io::ErrorKind::NotFound => {
            DirBuilder::new().recursive(true).mode(0o700).create(path)?;
            path.symlink_metadata()?
        }
        Err(e) => return Err(e),
    };
    if !meta.is_dir() || meta.uid() != uid() || meta.mode() & 0o077 != 0 {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            "expected private directory owned by this user",
        ));
    }
    Ok(())
}
#[derive(Clone, Copy)]
pub enum Service {
    Node,
    Keeper,
}
impl Service {
    pub fn name(self) -> &'static str {
        match self {
            Self::Keeper => "gentrix-keeper",
            Self::Node => "gentrix-node",
        }
    }
    pub fn exe(self) -> io::Result<PathBuf> {
        Ok(env::current_exe()?.with_file_name(self.name()))
    }
    fn socket(self) -> io::Result<PathBuf> {
        let runtime = PathBuf::from(env::var_os("XDG_RUNTIME_DIR").ok_or_else(|| {
            io::Error::other("set XDG_RUNTIME_DIR to a private runtime directory")
        })?);
        private_dir(&runtime)?;
        let root = runtime.join("gentrix");
        private_dir(&root)?;
        Ok(root.join(self.name()).with_extension("sock"))
    }
    fn role(self) -> Role {
        match self {
            Self::Node => Role::Client,
            Self::Keeper => Role::Node,
        }
    }
}

/// Serialize competing launchers separately from the lifetime locks used
/// by the services themselves. An incompatible live peer is never replaced.
pub fn start() -> io::Result<Peer> {
    ensure(None)
}

/// Only the coordinator can be missing on a reconnect. The new coordinator
/// checks this incarnation before opening storage; verify its greeting too.
pub fn reconnect(instance: Instance) -> io::Result<Peer> {
    let peer = ensure(Some(instance))?;
    if peer.instance != instance {
        return Err(io::Error::other(
            "keeper changed; reopen to inspect the new desk",
        ));
    }
    Ok(peer)
}

fn ensure(expected: Option<Instance>) -> io::Result<Peer> {
    let absent = |e: &io::Error| {
        matches!(
            e.kind(),
            io::ErrorKind::NotFound | io::ErrorKind::ConnectionRefused
        )
    };
    match Peer::connect(Service::Node) {
        Err(e) if absent(&e) => (),
        result => return result,
    }
    let lock = OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .custom_flags(libc::O_NOFOLLOW)
        .mode(0o600)
        .open(Service::Node.socket()?.with_extension("startup"))?;
    lock.lock()?;
    match Peer::connect(Service::Node) {
        Err(e) if absent(&e) => (),
        result => return result,
    }
    let keeper = Service::Keeper;
    match UnixStream::connect(keeper.socket()?) {
        Ok(stream) => verify(&stream, Some(keeper))?,
        Err(e) if absent(&e) && expected.is_none() => launch(keeper, None)?,
        Err(e) if absent(&e) => {
            return Err(io::Error::other(
                "original keeper unavailable; no service started",
            ));
        }
        Err(e) => return Err(e),
    }
    launch(Service::Node, expected)?;
    Peer::connect(Service::Node)
}

fn launch(service: Service, expected: Option<Instance>) -> io::Result<()> {
    let mut command = Command::new(service.exe()?);
    if let Some(instance) = expected {
        command
            .arg("--reconnect")
            .arg(instance.boot.to_string())
            .arg(instance.keeper.to_string());
    }
    command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .current_dir("/");
    // SAFETY: neither fork hook performs heap allocation or takes locks.
    // Mark inherited descriptors close-on-exec, including the launch lock.
    unsafe {
        command.pre_exec(|| {
            if libc::setsid() < 0
                || libc::syscall(
                    libc::SYS_close_range,
                    3u32,
                    u32::MAX,
                    libc::CLOSE_RANGE_CLOEXEC,
                ) < 0
            {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let mut child = command.spawn()?;
    let mut stdout = child.stdout.take().unwrap();
    let mut ready = libc::pollfd {
        fd: stdout.as_raw_fd(),
        events: libc::POLLIN,
        revents: 0,
    };
    // SAFETY: one live descriptor; don't wait indefinitely for a damaged store.
    let n = unsafe { libc::poll(&mut ready, 1, 10_000) };
    if n < 0 {
        return Err(io::Error::last_os_error());
    }
    if n == 0 {
        return Err(io::Error::new(
            io::ErrorKind::TimedOut,
            "service startup unresolved; inspect before retrying",
        ));
    }
    let mut line = [0; 64];
    let n = stdout.read(&mut line)?;
    if line[..n] != *format!("{} ready\n", service.name()).as_bytes() {
        let _ = child.try_wait();
        if expected.is_some() {
            return Err(io::Error::other(
                "could not confirm the original keeper; inspect the local services",
            ));
        }
        return Err(io::Error::other(format!(
            "{} did not start; run it in the foreground for diagnostics",
            service.name()
        )));
    }
    Ok(())
}

fn credentials(stream: &UnixStream) -> io::Result<libc::ucred> {
    let mut cred = libc::ucred {
        pid: 0,
        uid: 0,
        gid: 0,
    };
    let mut len = size_of::<libc::ucred>() as libc::socklen_t;
    // SAFETY: SO_PEERCRED writes at most len bytes to a live, aligned ucred.
    if unsafe {
        libc::getsockopt(
            stream.as_raw_fd(),
            libc::SOL_SOCKET,
            libc::SO_PEERCRED,
            (&raw mut cred).cast(),
            &mut len,
        )
    } != 0
    {
        return Err(io::Error::last_os_error());
    }
    if len as usize != size_of::<libc::ucred>() || cred.uid != uid() {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    Ok(cred)
}
fn verify(stream: &UnixStream, expected: Option<Service>) -> io::Result<()> {
    let cred = credentials(stream)?;
    if let Some(service) = expected {
        let peer = fs::metadata(format!("/proc/{}/exe", cred.pid))?;
        let expected = fs::metadata(service.exe()?)?;
        if (peer.dev(), peer.ino()) != (expected.dev(), expected.ino()) {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "unexpected service binary; inspect installed versions",
            ));
        }
    }
    Ok(())
}

/// Maximum client channels. Each submits at most one synchronous job command at a time.
pub const CONNECTION_LIMIT: usize = 64;

pub struct Listener {
    socket: UnixListener,
    _lock: File,
    service: Service,
}
impl Listener {
    pub fn bind(service: Service) -> io::Result<Self> {
        let path = service.socket()?;
        let lock = OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(false)
            .custom_flags(libc::O_NOFOLLOW)
            .mode(0o600)
            .open(path.with_extension("lock"))?;
        lock.try_lock().map_err(|_| {
            io::Error::new(
                io::ErrorKind::AddrInUse,
                "service is already starting or running",
            )
        })?;
        match path.symlink_metadata() {
            Ok(m) if m.file_type().is_socket() && m.uid() == uid() => {
                match UnixStream::connect(&path) {
                    Err(e) if e.kind() == io::ErrorKind::ConnectionRefused => {
                        fs::remove_file(&path)?
                    }
                    Err(e) => return Err(e),
                    Ok(_) => return Err(io::ErrorKind::AddrInUse.into()),
                }
            }
            Ok(_) => return Err(io::ErrorKind::AlreadyExists.into()),
            Err(e) if e.kind() == io::ErrorKind::NotFound => (),
            Err(e) => return Err(e),
        }
        Ok(Self {
            socket: UnixListener::bind(path)?,
            _lock: lock,
            service,
        })
    }
    pub fn serve(
        self,
        handler: impl Fn(Channel) -> io::Result<()> + Send + Sync + 'static,
    ) -> io::Result<()> {
        let handler = Arc::new(handler);
        let count = Arc::new(AtomicUsize::new(0));
        // The node also keeps its own witness/event feed. The keeper limits
        // channels that can post job work separately, including final detach.
        let limit = CONNECTION_LIMIT + usize::from(matches!(self.service, Service::Keeper));
        for stream in self.socket.incoming() {
            let stream = stream?;
            let expected = matches!(self.service, Service::Keeper).then_some(Service::Node);
            if count.load(Ordering::Relaxed) >= limit || verify(&stream, expected).is_err() {
                continue;
            }
            let handler = handler.clone();
            let live = count.clone();
            count.fetch_add(1, Ordering::Relaxed);
            struct Slot(Arc<AtomicUsize>);
            impl Drop for Slot {
                fn drop(&mut self) {
                    self.0.fetch_sub(1, Ordering::Relaxed);
                }
            }
            let slot = Slot(live);
            let _ = thread::Builder::new()
                .name("connection".into())
                .spawn(move || {
                    let _slot = slot;
                    if let Ok(c) = Channel::new(stream) {
                        let _ = handler(c);
                    }
                });
        }
        Ok(())
    }
}

pub mod footprint;
pub mod memory;
mod owner;
pub use owner::OwnerPipe;
mod methods;
pub mod project;
pub mod recovery_folder;
pub mod scope;
pub use methods::{METHOD_EFFECTS, METHODS};

// Node projections with no keeper-side method or execution dependency.
fn node_only(name: &str) -> bool {
    matches!(
        name,
        "operation.pending"
            | "operation.receipt"
            | "layout.interrupted"
            | "layout.earlier"
            | "layout.find_task"
            | "layout.find_target"
            | "layout.references"
            | "task.references"
            | "layout.later"
            | "layout.exits"
            | "layout.losses"
            | "layout.folder"
            | "storage.footprint"
            | "storage.capacity"
            | "storage.stage"
            | "files.create"
            | "project.relocate"
            | "gents.adapter"
            | "gents.runtime"
            | "gents.continuation"
            | "gents.read"
            | "gents.link"
            | "gents.session_links"
            | "gents.link_check"
            | "gents.request_check"
            | "gents.origin"
            | "gents.requests"
            | "gents.updates"
            | "gents.inbox"
            | "gents.questions"
            | "gents.question"
            | "gents.question_state"
            | "gents.queue"
            | "gents.reorder"
            | "gents.message"
            | "gents.reply"
            | "gents.usage"
            | "gents.tools"
    )
}

fn method(action: &Action) -> &'static str {
    match action {
        Action::Describe {} => "describe",
        Action::Components {} => "host.components",
        Action::KeeperCapacity {} => "host.capacity",
        Action::GentsAdapter {} => "gents.adapter",
        Action::GentsRuntime {} => "gents.runtime",
        Action::GentsContinuation(_) => "gents.continuation",
        Action::GentsList {} | Action::GentsShow(_) => "gents.read",
        Action::GentsLink { .. } | Action::GentsLinked { .. } => "gents.link",
        Action::GentsSessionLinks(_) => "gents.session_links",
        Action::GentsLinkCheck { .. } => "gents.link_check",
        Action::GentsRequestCheck(_) => "gents.request_check",
        Action::GentsOrigin(_) => "gents.origin",
        Action::GentsRequests { updates: true, .. } => "gents.updates",
        Action::GentsRequests { .. } => "gents.requests",
        Action::GentsInbox {} => "gents.inbox",
        Action::GentsQuestions(_) => "gents.questions",
        Action::GentsQuestion(_) => "gents.question",
        Action::GentsQuestionState(_) => "gents.question_state",
        Action::GentsQueue(_) => "gents.queue",
        Action::GentsReorder { .. } => "gents.reorder",
        Action::GentsMessage(_) => "gents.message",
        Action::GentsReply(_) => "gents.reply",
        Action::GentsUsage(_) => "gents.usage",
        Action::GentsTools(_) => "gents.tools",
        Action::Observe { .. } | Action::Events { .. } => "events.subscribe",
        Action::FollowEvents { .. } => "events.follow",
        Action::FollowPressure { .. } => "pressure.follow",
        Action::Power { .. } => "host.power",
        Action::BuildGate { .. } => "build.gate",
        Action::AdmitBuild(_) => "build.track",
        Action::WaitExit { .. } => "program.exit",
        Action::WaitOutput { .. } => "output.wait",
        Action::Open(_) => "run.open",
        Action::OpenManaged { .. } => "run.managed",
        Action::Allocation { .. } => "operation.finish",
        Action::Projects {} | Action::ReviewProject { .. } => "project.inspect",
        Action::AdoptProject { .. } => "project.adopt",
        Action::PromoteScratch { .. } => "project.promote",
        Action::ReviewRelocation { .. } | Action::RelocateProject(_) => "project.relocate",
        Action::CreateFile { .. } => "files.create",
        Action::OpenProject { .. } | Action::SplitProject { .. } => "project.open",
        Action::OpenIn { .. } => "space.open",
        Action::ProgramTab { .. } => "program.tab",
        Action::ProgramSplit(_) => "program.split",
        Action::CreateSpace { .. } => "space.create",
        Action::RenameSpace { .. } => "space.rename",
        Action::MoveTabs(_) => "tab.move_many",
        Action::ParkTabs(_) => "tab.park_many",
        Action::TransferPane(_) => "pane.transfer",
        Action::ReviewArrangement { .. }
        | Action::Edit(Edit {
            change: Change::RestoreArrangement { .. },
            ..
        }) => "pane.arrange_history",
        Action::Edit(Edit {
            change: Change::Arrange(Arrangement::PlaceGroup { .. }),
            ..
        }) => "pane.arrange_group",
        Action::Edit(Edit {
            change: Change::Arrange(_),
            ..
        }) => "pane.arrange",
        Action::Edit(Edit {
            change: Change::Move { .. },
            ..
        }) => "tab.move",
        Action::Initialize(_) => "space.initialize",
        Action::Split { .. } => "pane.split",
        Action::Tabs {} => "tab.inspect",
        Action::ReviewEmergency(_)
        | Action::EmergencyStop { .. }
        | Action::InspectEmergency { .. } => "run.emergency",
        Action::ReviewEnd { .. }
        | Action::Edit(Edit {
            change: Change::End { .. },
            ..
        }) => "tab.end",
        Action::ReviewStop { .. }
        | Action::Edit(Edit {
            change: Change::Stop { .. },
            ..
        }) => "run.stop",
        Action::ReviewClose { .. }
        | Action::Edit(Edit {
            change: Change::Close { .. },
            ..
        }) => "pane.close",
        Action::Edit(_) => "tab.edit",
        Action::Saved {} => "layout.saved",
        Action::FindRecovery(_) => "layout.find_task",
        Action::FindRecoveryTarget(_) => "layout.find_target",
        Action::Interrupted(_) => "layout.interrupted",
        Action::EarlierLayouts {} | Action::EarlierLayout { .. } | Action::EarlierEvidence(_) => {
            "layout.earlier"
        }
        Action::SaveFolder { .. } | Action::SavedFolder { .. } => "layout.folder",
        Action::Storage {} | Action::KeeperWitness {} => "storage.status",
        Action::Footprint {} => "storage.footprint",
        Action::Capacity {} => "storage.capacity",
        Action::Temporaries {} | Action::TemporaryOpen { .. } => "storage.temporary",
        Action::Journal {} => "journal.status",
        Action::Pending {} => "operation.pending",
        Action::Receipt { .. } => "operation.receipt",
        Action::Inspect { .. } | Action::List {} => "run.inspect",
        Action::Resolve(_) => "task.resolve",
        Action::TaskReferences { .. } => "task.references",
        Action::Destinations {} => "task.search",
        Action::StartingFolder { .. } => "run.folders",
        Action::ScratchFolder { .. } => "run.scratch",
        Action::Processes { .. } => "run.processes",
        Action::Resources { .. } => "run.resources",
        Action::Memory { .. } => "run.memory",
        Action::Pressure { .. } => "run.pressure",
        Action::Retention { .. } => "pane.retention",
        Action::ReleaseCache(_) => "viewport.release",
        Action::ViewportCache {} => "viewport.cache",
        Action::Attach { .. } | Action::Detach { .. } => "view.attach",
        Action::Capture { .. } | Action::Watch { .. } => "pane.capture",
        Action::Viewport { .. } => "viewport.v1",
        Action::Follow { .. } => "viewport.follow",
        Action::History { .. } => "pane.history",
        Action::Reports { .. } => "program.reports",
        Action::ReportTimeline { .. } => "program.timeline",
        Action::ProgramEvidence { screen: false, .. } => "program.evidence",
        Action::ProgramEvidence { screen: true, .. } => "program.screen_hint",
        Action::Reporter { .. } => "program.reporter",
        Action::Report { .. } => "program.report",
        Action::BlockedReports { .. } => "program.blocked",
        Action::Link(_) => "pane.link",
        Action::Marked { .. } => "pane.marked",
        Action::Controls { .. } => "terminal.controls",
        Action::PasteStatus { .. } | Action::AcknowledgePaste { .. } => "terminal.paste",
        Action::Maintain {
            operation: Maintenance::ClearAbovePrompt,
            ..
        } => "terminal.clear_prompt",
        Action::Maintain { .. } => "terminal.maintain",
        Action::Input(Input {
            kind: InputKind::Key,
            ..
        }) => "terminal.key",
        Action::Input(Input {
            kind: InputKind::Mouse,
            ..
        }) => "terminal.mouse",
        Action::Input(Input {
            kind: InputKind::PlainSubmit | InputKind::PasteSubmit | InputKind::PasteSubmitEnd,
            ..
        }) => "terminal.submit",
        Action::Input(input) if input.kind != InputKind::Bytes => "terminal.paste",
        Action::Input(_)
        | Action::Grant {
            right: Right::Write,
            ..
        }
        | Action::Release {
            right: Right::Write,
            ..
        } => "terminal.input",
        Action::Resize { .. }
        | Action::Grant {
            right: Right::Size, ..
        }
        | Action::Release {
            right: Right::Size, ..
        } => "terminal.resize",
        Action::Wait { .. } => "program.wait",
        Action::Cancel { .. } => "operation.cancel",
    }
}
fn invalid(_: Refusal) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, "invalid protocol frame")
}
/// A reader can be cancelled without handing out a second protocol writer.
pub struct Interrupt(UnixStream);

impl Interrupt {
    pub fn cancel(self) {
        let _ = self.0.shutdown(std::net::Shutdown::Both);
    }
}

enum Downstream<'a> {
    Protocol(&'a Channel),
    Consumer(BorrowedFd<'a>),
}

// Only the initial readiness wait has no timeout. Every partial response
// still has the normal deadline. Exactly one request can be outstanding, so
// an early second request also terminates the downstream connection.
fn wait_readable(
    source: &impl AsRawFd,
    downstream: Option<Downstream<'_>>,
    deadline: Option<Instant>,
) -> io::Result<()> {
    let (fd, events) = match downstream {
        None => (-1, 0),
        Some(Downstream::Protocol(c)) => (c.stream.as_raw_fd(), libc::POLLIN | libc::POLLRDHUP),
        // Watch the reader of a Qt socket or stdout pipe. Ordinary input on
        // an interactive terminal is not cancellation and must not be read.
        Some(Downstream::Consumer(fd)) => (fd.as_raw_fd(), libc::POLLRDHUP),
    };
    let mut fds = [
        libc::pollfd {
            fd: source.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        },
        libc::pollfd {
            fd,
            events,
            revents: 0,
        },
    ];
    loop {
        let timeout = match deadline {
            None => -1,
            Some(t) => {
                let left = t.saturating_duration_since(Instant::now());
                if left.is_zero() {
                    return Err(io::ErrorKind::TimedOut.into());
                }
                i32::try_from(left.as_millis() + 1).unwrap_or(i32::MAX)
            }
        };
        // SAFETY: both descriptors are borrowed for the duration of poll;
        // a negative second descriptor is ignored by the kernel.
        let count = unsafe { libc::poll(fds.as_mut_ptr(), fds.len() as _, timeout) };
        if count == 0 {
            return Err(io::ErrorKind::TimedOut.into());
        }
        if count > 0 {
            if fds[1].revents != 0 {
                return Err(io::ErrorKind::ConnectionAborted.into());
            }
            return Ok(());
        }
        let e = io::Error::last_os_error();
        if e.kind() != io::ErrorKind::Interrupted {
            return Err(e);
        }
    }
}

pub struct Channel {
    stream: UnixStream,
    limits: Limits,
    methods: Vec<String>,
}
impl Channel {
    pub fn peer_pid(&self) -> io::Result<u32> {
        let pid = credentials(&self.stream)?.pid;
        if pid <= 0 {
            return Err(io::ErrorKind::PermissionDenied.into());
        }
        Ok(pid as u32)
    }

    /// Only installed interactive clients implement the end-review ceremony.
    /// This prevents accidental control from other wire clients, not attacks
    /// by programs with unrestricted access to the same user's account.
    pub fn review_client(&self) -> io::Result<bool> {
        let cred = credentials(&self.stream)?;
        let peer = fs::metadata(format!("/proc/{}/exe", cred.pid))?;
        let node = env::current_exe()?;
        for name in ["gentrix", "gentrix-qt"] {
            let installed = match fs::metadata(node.with_file_name(name)) {
                Ok(file) => file,
                Err(e) if e.kind() == io::ErrorKind::NotFound => continue,
                Err(e) => return Err(e),
            };
            if (peer.dev(), peer.ino()) == (installed.dev(), installed.ino()) {
                return Ok(true);
            }
        }
        Ok(false)
    }

    fn new(stream: UnixStream) -> io::Result<Self> {
        stream.set_read_timeout(Some(Duration::from_secs(10)))?;
        stream.set_write_timeout(Some(Duration::from_secs(10)))?;
        Ok(Self {
            stream,
            limits: Limits::LOCAL,
            methods: Vec::new(),
        })
    }
    fn send(&mut self, record: &impl Serialize) -> io::Result<()> {
        let data = serde_json::to_vec(record)?;
        if data.len() > self.limits.control as usize {
            return Err(io::ErrorKind::FileTooLarge.into());
        }
        self.stream.write_all(&(data.len() as u32).to_be_bytes())?;
        self.stream.write_all(&data)
    }
    fn receive<T: DeserializeOwned>(&mut self) -> io::Result<T> {
        let mut head = [0; 4];
        self.stream.read_exact(&mut head)?;
        let mut data = vec![0; length(head, self.limits.control as usize).map_err(invalid)?];
        self.stream.read_exact(&mut data)?;
        decode(&data).map_err(invalid)
    }
    pub fn accept_node(&mut self, instance: Instance) -> io::Result<()> {
        let hello = self.receive()?;
        self.accept(hello, Role::Node, instance, |name| {
            !node_only(name) && METHODS.contains(&name)
        })
    }

    /// Forwarded methods must survive negotiation on this client's exact
    /// keeper stream. Node-local reads have no upstream dependency.
    pub fn accept_client(&mut self, instance: Instance) -> io::Result<Peer> {
        let hello: Hello = self.receive()?;
        // Do not haul image bodies over the keeper socket just to discard
        // them at the node. Keep its other internal capabilities independent
        // of what the downstream client requested.
        let methods = METHODS.iter().copied().filter(|&name| {
            !matches!(name, "viewport.images" | "viewport.image_notice")
                || hello
                    .required
                    .iter()
                    .chain(&hello.optional)
                    .any(|s| s == name)
        });
        let keeper = Peer::negotiate(Service::Keeper, methods)?;
        if keeper.instance != instance {
            return Err(io::Error::other("keeper changed; restart the coordinator"));
        }
        self.accept(hello, Role::Client, instance, |name| {
            // An older keeper can omit its own build, never the node's.
            name == "host.components" || node_only(name) || keeper.supports(name)
        })?;
        Ok(keeper)
    }

    fn accept(
        &mut self,
        hello: Hello,
        role: Role,
        instance: Instance,
        allowed: impl Fn(&str) -> bool,
    ) -> io::Result<()> {
        let welcome = match hello.negotiate(
            role,
            allowed,
            instance,
            ConnectionId::new(nonce()?).unwrap(),
        ) {
            Ok(w) => w,
            Err(reason) => {
                self.send(&Greeting::Refused(reason))?;
                return Err(invalid(reason));
            }
        };
        self.limits = welcome.limits;
        self.methods = welcome.capabilities.clone();
        self.send(&Greeting::Welcome(welcome))?;
        self.stream.set_read_timeout(None)
    }
    /// Only negotiated graphics readers need the owner to project pixel bodies.
    pub fn wants_images(&self) -> bool {
        self.methods.iter().any(|name| name == "viewport.images")
    }

    fn supports(&self, action: &Action) -> bool {
        let required = method(action);
        if !self.methods.iter().any(|m| m == required) {
            return false;
        }
        match action {
            Action::PromoteScratch { .. } => {
                self.methods.iter().any(|m| m == "project.inspect")
                    && self.methods.iter().any(|m| m == "run.scratch")
            }
            Action::Allocation { request, .. } => {
                let needs = match (request.origin, &request.project, &request.placement) {
                    (ShellOrigin::Initial, _, _) => "space.initialize",
                    (_, Some(_), _) => "project.open",
                    (_, _, Some(_)) => "pane.split",
                    _ => "space.open",
                };
                self.methods.iter().any(|method| method == needs)
                    && (request.scratch.is_none()
                        || self.methods.iter().any(|m| m == "shell.scratch"))
                    && (request.budget.is_none()
                        || self.methods.iter().any(|m| m == "shell.managed")
                            && self.methods.iter().any(|m| m == "run.managed")
                            && (request.project.is_none()
                                || self.methods.iter().any(|m| m == "shell.managed_project")
                                    && (request.placement.is_none()
                                        || self
                                            .methods
                                            .iter()
                                            .any(|m| m == "shell.managed_project_split")
                                            && self.methods.iter().any(|m| m == "pane.split"))))
                    && (request.directory.is_none()
                        || self.methods.iter().any(|m| m == "shell.directory")
                            && (request.placement.is_none()
                                || self.methods.iter().any(|m| m == "shell.split_directory")))
            }
            Action::ReviewArrangement { .. }
            | Action::Edit(Edit {
                change:
                    Change::RestoreArrangement { .. } | Change::Arrange(Arrangement::PlaceGroup { .. }),
                ..
            }) => self.methods.iter().any(|m| m == "pane.arrange"),
            Action::WaitOutput {
                after: Some(OutputMark::Bells(_)),
                ..
            } => self.methods.iter().any(|m| m == "output.bells"),
            Action::Follow { .. } => self.methods.iter().any(|m| m == "viewport.v1"),
            Action::FollowEvents { .. } => self.methods.iter().any(|m| m == "events.subscribe"),
            Action::FollowPressure { .. } => self.methods.iter().any(|m| m == "run.pressure"),
            Action::History { styled: true, .. } | Action::Marked { styled: true, .. } => {
                self.methods.iter().any(|m| m == "pane.styled")
            }
            Action::Input(Input {
                kind: InputKind::PlainSubmit | InputKind::PasteSubmit | InputKind::PasteSubmitEnd,
                ..
            }) => ["terminal.input", "terminal.paste", "terminal.key"]
                .into_iter()
                .all(|name| self.methods.iter().any(|m| m == name)),
            Action::Maintain { .. }
            | Action::Input(Input {
                kind: InputKind::Key | InputKind::Mouse,
                ..
            }) => self.methods.iter().any(|m| m == "terminal.input"),
            Action::ProgramTab { .. } => {
                self.methods.iter().any(|m| m == "space.open")
                    && self.methods.iter().any(|m| m == "shell.directory")
            }
            Action::ProgramSplit(request) => {
                ["program.tab", "space.open", "shell.directory", "pane.split"]
                    .into_iter()
                    .all(|name| self.methods.iter().any(|m| m == name))
                    && (request.project.is_none()
                        || self.methods.iter().any(|m| m == "project.open"))
            }
            Action::OpenManaged { launch, space, .. } => {
                (space.is_none() || self.methods.iter().any(|m| m == "space.open"))
                    && (launch.cell_pixels.is_none()
                        || self.methods.iter().any(|m| m == "terminal.cell_pixels"))
            }
            Action::Open(launch)
            | Action::Initialize(launch)
            | Action::OpenIn { launch, .. }
            | Action::OpenProject { launch, .. }
            | Action::Split { launch, .. }
            | Action::SplitProject { launch, .. }
                if launch.cell_pixels.is_some() =>
            {
                self.methods.iter().any(|m| m == "terminal.cell_pixels")
            }
            _ => true,
        }
    }

    pub fn wait_for_change(&self, wake: &File) -> io::Result<()> {
        wait_readable(wake, Some(Downstream::Protocol(self)), None)
    }
    /// Drop even a blocked native reader when its requesting view disconnects.
    pub fn wait_for_reader(&self, fd: &impl AsRawFd, deadline: Instant) -> io::Result<()> {
        wait_readable(fd, Some(Downstream::Protocol(self)), Some(deadline))
    }

    /// A reserved external effect may already have happened. Keep collecting
    /// its receipt until the original deadline, even if the viewer went away.
    pub fn wait_for_receipt(fd: &impl AsRawFd, deadline: Instant) -> io::Result<()> {
        wait_readable(fd, None, Some(deadline))
    }

    pub fn next_request(&mut self) -> io::Result<(Request, Vec<u8>)> {
        // No timeout while a reader is idle. Once a frame starts, bound partial reads.
        let mut byte = [0; 1];
        self.stream.read_exact(&mut byte)?;
        self.stream
            .set_read_timeout(Some(Duration::from_secs(10)))?;
        let mut head = [byte[0]; 4];
        self.stream.read_exact(&mut head[1..])?;
        let mut data = vec![0; length(head, self.limits.control as usize).map_err(invalid)?];
        self.stream.read_exact(&mut data)?;
        let req: Request = decode(&data).map_err(invalid)?;
        if !self.supports(&req.action) {
            return Err(invalid(Refusal::Unsupported));
        }
        let mut bytes = Vec::new();
        if let Action::Input(input) = &req.action {
            if input.length == 0 || input.length > self.limits.input {
                return Err(invalid(Refusal::Invalid));
            }
            bytes.resize(input.length as usize, 0);
            self.stream.read_exact(&mut bytes)?;
        }
        self.stream.set_read_timeout(None)?;
        Ok((req, bytes))
    }
    pub fn respond(&mut self, call_id: Revision, mut outcome: Outcome) -> io::Result<()> {
        if let Outcome::Storage { stage, .. } = &mut outcome
            && !self.methods.iter().any(|m| m == "storage.stage")
        {
            *stage = None;
        }
        if let Outcome::Memory(sample) = &mut outcome
            && !self.methods.iter().any(|m| m == "build.track")
        {
            sample.builds = None;
        }
        if let Outcome::PressureAlerts(report) = &mut outcome
            && !self.methods.iter().any(|m| m == "build.gate")
        {
            report.builds = None;
        }
        if let Outcome::GentsQueue(queue) = &mut outcome {
            queue.can_reorder &= self.methods.iter().any(|m| m == "gents.reorder");
        }
        if !self.methods.iter().any(|m| m == "task.resolve") {
            match &mut outcome {
                Outcome::Tabs { layout, .. } => layout.tasks.clear(),
                Outcome::Saved(Some(saved)) => saved.layout.tasks.clear(),
                _ => (),
            }
        }
        if let Outcome::FileCreateReview { root, .. } = &mut outcome
            && !self.methods.iter().any(|m| m == "project.relocate")
        {
            *root = None;
        }
        if !self.methods.iter().any(|m| m == "project.inspect") {
            // Prior clients can navigate by task without knowing its optional
            // launch provenance. Do not disclose catalog paths via inspect.
            let bindings = match &mut outcome {
                Outcome::Tabs { layout, .. } => Some(&mut layout.tasks),
                Outcome::Saved(Some(s)) => Some(&mut s.layout.tasks),
                Outcome::Observation(s) => Some(&mut s.layout.tasks),
                Outcome::Destinations { layout, .. } => Some(&mut layout.tasks),
                Outcome::Located(l) => {
                    l.project = None;
                    None
                }
                Outcome::Adopted(_) if !self.methods.iter().any(|m| m == "project.adopt") => {
                    outcome = Outcome::Refused(Refusal::Unsupported);
                    None
                }
                _ => None,
            };
            if let Some(bindings) = bindings {
                for binding in bindings {
                    binding.project = None;
                }
            }
        }
        // Hiding fork IDs or retirements would leave old clients with stale
        // pane positions. Even an empty retirement list marks a transfer.
        let supports = |name: &str| self.methods.iter().any(|m| m == name);
        if matches!(outcome, Outcome::Pressure(_) | Outcome::PressureAlerts(_))
            && !supports("build.pressure")
        {
            match &mut outcome {
                Outcome::Pressure(report) => report.builds = None,
                Outcome::PressureAlerts(report) => {
                    for group in report
                        .alerts
                        .iter_mut()
                        .filter_map(|alert| alert.group.as_mut())
                    {
                        group.builds.clear();
                    }
                }
                _ => unreachable!(),
            }
        }
        if let Outcome::Memory(sample) = &mut outcome
            && !supports("run.managed")
        {
            sample.managed = None;
        }
        if let Outcome::Interrupted(record) = &mut outcome
            && (!supports("layout.references") || !self.review_client()?)
        {
            record.references = None;
        }
        let kernel = supports("run.oom");
        if !kernel || !supports("run.oomd") {
            let filter = |fact: &mut Option<ScopeOom>| {
                if let Some(scope) = fact {
                    scope.oomd = None;
                    if !kernel || scope.kills.is_none() {
                        *fact = None;
                    }
                }
            };
            let strip = |program: &mut Program| {
                filter(&mut program.workload_oom);
                if let Some(loss) = &mut program.owner_loss {
                    filter(&mut loss.owner_oom);
                }
            };
            match &mut outcome {
                Outcome::Tabs { unavailable, .. } => unavailable.iter_mut().for_each(strip),
                Outcome::Observation(snapshot) => snapshot.programs.iter_mut().for_each(strip),
                Outcome::Events { events, .. } => {
                    for event in events {
                        if let Activity::Program(program) | Activity::Opened { program, .. } =
                            &mut event.activity
                        {
                            strip(program);
                        }
                    }
                }
                Outcome::Saved(Some(saved)) => {
                    for loss in &mut saved.observed_losses {
                        filter(&mut loss.owner_loss.owner_oom);
                    }
                    for observed in &mut saved.observed_exits {
                        filter(&mut observed.workload_oom);
                    }
                }
                Outcome::Interrupted(record) => {
                    if let Some(loss) = &mut record.observed_loss {
                        filter(&mut loss.owner_loss.owner_oom);
                    }
                    if let Some(exit) = &mut record.observed_exit {
                        filter(&mut exit.workload_oom);
                    }
                }
                _ => (),
            }
        }
        if let Outcome::Destinations { unavailable, .. } = &mut outcome
            && !supports("task.search_losses")
        {
            unavailable.clear();
        }
        let interruptions = supports("run.interruptions");
        if !interruptions && let Outcome::Tabs { unavailable, .. } = &mut outcome {
            unavailable.clear();
        }
        // Older readers require ascending fork IDs. Never sort or renumber
        // a wrapped subtree: doing so would change its shape or local sizes.
        let wrapped = |tab: &Tab| {
            tab.splits
                .windows(2)
                .any(|pair| pair[0].fork > pair[1].fork)
        };
        let incompatible = |layout: &Layout| {
            (layout.retired.is_some() && !supports("pane.transfer"))
                || (layout.renames.is_some() && !supports("space.rename"))
                || (!layout.closed.is_empty() && !supports("pane.close"))
                || (!supports("pane.arrange_group") && layout.tabs.iter().any(wrapped))
                || (!supports("pane.arrange")
                    && layout
                        .tabs
                        .iter()
                        .any(|tab| tab.splits.first().is_some_and(|b| b.fork.is_some())))
        };
        let unsupported = match &outcome {
            Outcome::PartialInventory { .. } => !supports("run.managed"),
            Outcome::Tabs { layout, .. } => incompatible(layout),
            Outcome::Destinations { layout, .. } => incompatible(layout),
            Outcome::ArrangementReview(review) => {
                !supports("pane.arrange_group") && wrapped(&review.after)
            }
            Outcome::Saved(Some(saved)) => {
                incompatible(&saved.layout)
                    || (!saved.later.is_empty() && !supports("layout.later"))
                    || (!saved.observed_exits.is_empty() && !supports("layout.exits"))
                    || (!saved.observed_losses.is_empty() && !supports("layout.losses"))
            }
            Outcome::Interrupted(record) => {
                (record.later.is_some() && !supports("layout.later"))
                    || (record.observed_exit.is_some() && !supports("layout.exits"))
                    || (record.observed_loss.is_some() && !supports("layout.losses"))
            }
            Outcome::Observation(s) => {
                incompatible(&s.layout)
                    || (!interruptions && s.programs.iter().any(|p| p.owner_loss.is_some()))
            }
            Outcome::Events { events, .. } => {
                let arrange = supports("pane.arrange");
                let promote = supports("project.promote");
                let transfer = supports("pane.transfer");
                let rename = supports("space.rename");
                let stop = supports("run.stop");
                let close = supports("pane.close");
                let emergency = supports("run.emergency");
                let reviews = supports("events.review_due");
                (!arrange
                    || !promote
                    || !transfer
                    || !rename
                    || !stop
                    || !close
                    || !emergency
                    || !interruptions
                    || !reviews)
                    && events.iter().any(|e| match e.activity {
                        Activity::Program(p) => !interruptions && p.owner_loss.is_some(),
                        Activity::Rearranged { .. } => !arrange,
                        Activity::Promoted { .. } => !promote,
                        Activity::Transferred { .. } => !transfer,
                        Activity::SpaceRenamed { .. } => !rename,
                        Activity::Signal { .. } => !stop,
                        Activity::Emergency { .. } => !emergency,
                        Activity::ReviewDue { .. } => !reviews,
                        Activity::Closed { .. } => !close,
                        _ => false,
                    })
            }
            // Inspect may encounter a newer receipt on an older connection.
            Outcome::Changed(c) if c.closed.is_some() => !supports("pane.close"),
            Outcome::Located(l) if l.closed.is_some() => !supports("pane.close"),
            Outcome::TaskReferences { .. } => {
                !supports("task.references") || !self.review_client()?
            }
            Outcome::GentsLinked(_) => !supports("gents.link") || !self.review_client()?,
            Outcome::GentsSessionLinks { .. } => {
                !supports("gents.session_links") || !self.review_client()?
            }
            Outcome::SavedFolder(_) => !supports("layout.folder") || !self.review_client()?,
            Outcome::GentsReordered(_) => !supports("gents.reorder") || !self.review_client()?,
            Outcome::FileCreated(_) => !supports("files.create") || !self.review_client()?,
            Outcome::ProjectRelocated(_) | Outcome::RelocationReview(_) => {
                !supports("project.relocate") || !self.review_client()?
            }
            Outcome::TransferredPane(_) => !supports("pane.transfer"),
            Outcome::PromotedScratch(_) => {
                !supports("project.promote")
                    || !supports("project.inspect")
                    || !supports("run.scratch")
            }
            Outcome::RenamedSpace(_) => !supports("space.rename"),
            Outcome::MovedTabs(_) => !supports("tab.move_many"),
            Outcome::ParkedTabs(_) => !supports("tab.park_many"),
            _ => false,
        };
        if unsupported {
            outcome = Outcome::Refused(Refusal::Unsupported);
        }
        // Never flatten a multi-space desk into the old single-space schema.
        // Older clients retain access to individual jobs and input streams.
        if !self.methods.iter().any(|m| m == "space.list") {
            let incompatible = match &outcome {
                Outcome::Tabs { layout, .. } => !layout.spaces.is_empty(),
                Outcome::Saved(Some(s)) => !s.layout.spaces.is_empty(),
                Outcome::Observation(s) => !s.layout.spaces.is_empty(),
                Outcome::Events { events, .. } => events.iter().any(|e| {
                    matches!(
                        e.activity,
                        Activity::SpaceCreated { .. }
                            | Activity::SpaceRenamed { .. }
                            | Activity::Moved { .. }
                            | Activity::Opened { space: Some(_), .. }
                    )
                }),
                Outcome::CreatedSpace(_) => !self.methods.iter().any(|m| m == "space.create"),
                Outcome::Changed(c) => {
                    c.destination.is_some() && !self.methods.iter().any(|m| m == "tab.move")
                }
                _ => false,
            };
            if incompatible {
                outcome = Outcome::Refused(Refusal::Unsupported);
            }
        }
        if let Outcome::Viewport(cut) = &mut outcome {
            if !self.methods.iter().any(|m| m == "terminal.mouse") {
                cut.mouse = None;
            }
            if !self.methods.iter().any(|m| m == "viewport.title") {
                cut.title = None;
            }
            if cut.images.is_some() && !self.wants_images() {
                cut.images = supports("viewport.image_notice").then_some(ImageUpdate::Omitted);
            }
            if !self.methods.iter().any(|m| m == "viewport.echo") {
                cut.canonical_echo = false;
            }
        }
        if !self.methods.iter().any(|m| m == "viewport.cells") {
            match &mut outcome {
                Outcome::Viewport(cut) => cut.omit_spans().map_err(invalid)?,
                Outcome::History { rows, .. } => {
                    for row in rows {
                        row.spans = None;
                    }
                }
                _ => (),
            }
        }
        let response = Response { call_id, outcome };
        match self.send(&response) {
            Ok(()) => {
                if let Outcome::Viewport(cut) = &response.outcome {
                    let mut parts: Vec<_> = cut
                        .packets
                        .iter()
                        .zip(&cut.lengths)
                        .map(|(row, &n)| io::IoSlice::new(&row[..n as usize]))
                        .collect();
                    if let Some(ImageUpdate::Draw(scene)) = &cut.images {
                        parts.extend(scene.sources.iter().map(|s| io::IoSlice::new(&s.pixels)));
                    }
                    let mut remaining = parts.as_mut_slice();
                    while !remaining.is_empty() {
                        match self.stream.write_vectored(remaining) {
                            Ok(0) => return Err(io::ErrorKind::WriteZero.into()),
                            Ok(n) => io::IoSlice::advance_slices(&mut remaining, n),
                            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                            Err(e) => return Err(e),
                        }
                    }
                }
                Ok(())
            }
            Err(e) if e.kind() == io::ErrorKind::FileTooLarge => self.send(&Response {
                call_id,
                outcome: Outcome::Refused(Refusal::Exhausted),
            }),
            r => r,
        }
    }
}

pub struct Peer {
    channel: Channel,
    pub instance: Instance,
    call: Revision,
}
impl Peer {
    pub fn connect(service: Service) -> io::Result<Self> {
        Self::negotiate(service, METHODS.iter().copied())
    }

    /// Read an ordinary or temporary target's mapped text and retained rows
    /// on one stream. No attachment, input, titles, raster bodies or mouse routing.
    pub fn text_view() -> io::Result<Self> {
        Self::negotiate(
            Service::Node,
            [
                "run.inspect",
                "task.resolve",
                "storage.temporary",
                "pane.retention",
                "pane.history",
                "pane.styled",
                "viewport.v1",
                "viewport.cells",
                "viewport.follow",
                "viewport.image_notice",
            ]
            .into_iter(),
        )
    }

    fn negotiate<'a>(service: Service, methods: impl Iterator<Item = &'a str>) -> io::Result<Self> {
        let stream = UnixStream::connect(service.socket()?)?;
        verify(&stream, Some(service))?;
        let mut channel = Channel::new(stream)?;
        // Only independent, additive commands can be absent on a draining
        // keeper. In particular, never relax layout, witness or grant checks.
        let (required, optional) = methods
            .filter(|s| matches!(service, Service::Node) || !node_only(s))
            .map(str::to_owned)
            .partition(|s| match service {
                Service::Keeper => !matches!(
                    s.as_str(),
                    "storage.temporary"
                        | "run.managed"
                        | "run.interruptions"
                        | "task.search_losses"
                        | "run.oom"
                        | "run.oomd"
                        | "operation.finish"
                        | "shell.first_slot"
                        | "shell.directory"
                        | "program.tab"
                        | "program.split"
                        | "program.script"
                        | "shell.scratch"
                        | "shell.split_directory"
                        | "shell.managed"
                        | "shell.managed_project"
                        | "shell.managed_project_split"
                        | "space.rename"
                        | "tab.move_many"
                        | "tab.park_many"
                        | "pane.transfer"
                        | "pane.arrange_history"
                        | "pane.arrange_group"
                        | "pane.close"
                        | "terminal.maintain"
                        | "terminal.clear_prompt"
                        | "terminal.submit"
                        | "terminal.controls"
                        | "output.bells"
                        | "pane.marked"
                        | "program.reports"
                        | "program.timeline"
                        | "program.evidence"
                        | "program.screen_hint"
                        | "program.reporter"
                        | "program.report"
                        | "program.blocked"
                        | "pane.link"
                        | "pane.styled"
                        | "viewport.title"
                        | "viewport.echo"
                        | "viewport.images"
                        | "viewport.image_notice"
                        | "run.folders"
                        | "run.scratch"
                        | "project.promote"
                        | "run.resources"
                        | "run.memory"
                        | "run.pressure"
                        | "pressure.follow"
                        | "host.power"
                        | "host.components"
                        | "host.capacity"
                        | "build.gate"
                        | "build.track"
                        | "build.pressure"
                        | "pane.retention"
                        | "viewport.release"
                        | "viewport.cache"
                        | "viewport.follow"
                        | "events.follow"
                        | "events.review_due"
                        | "run.stop"
                        | "run.emergency"
                ),
                Service::Node => s == "run.inspect",
            });
        let hello = Hello {
            min: VERSION,
            max: VERSION,
            platform: "linux".into(),
            role: service.role(),
            required,
            optional,
            limits: Limits::LOCAL,
        };
        channel.send(&hello)?;
        let Greeting::Welcome(w) = channel.receive()? else {
            return Err(io::Error::other("service refused handshake"));
        };
        if w.version != VERSION
            || w.limits != Limits::LOCAL
            || !hello.required.iter().all(|c| w.capabilities.contains(c))
            || w.capabilities
                .iter()
                .any(|c| !hello.required.contains(c) && !hello.optional.contains(c))
        {
            return Err(invalid(Refusal::Unsupported));
        }
        channel.methods = w.capabilities;
        Ok(Self {
            channel,
            instance: w.instance,
            call: Revision(0),
        })
    }
    pub fn supports(&self, name: &str) -> bool {
        self.channel.methods.iter().any(|m| m == name)
    }
    pub fn interrupt_handle(&self) -> io::Result<Interrupt> {
        self.channel.stream.try_clone().map(Interrupt)
    }

    pub fn forward_subscription(
        &mut self,
        action: Action,
        client: &Channel,
    ) -> io::Result<Outcome> {
        self.exchange(action, &[], Some(Downstream::Protocol(client)))
    }

    pub fn wait_pressure(
        &mut self,
        after: Option<Revision>,
        consumer: BorrowedFd<'_>,
    ) -> io::Result<Outcome> {
        let action = Action::FollowPressure {
            instance: self.instance,
            after,
        };
        self.exchange(action, &[], Some(Downstream::Consumer(consumer)))
    }

    pub fn wait_events(
        &mut self,
        after: EventCursor,
        consumer: BorrowedFd<'_>,
    ) -> io::Result<Outcome> {
        let action = if self.supports("events.follow") {
            Action::FollowEvents { after }
        } else {
            Action::Events {
                after,
                millis: 5000,
            }
        };
        self.exchange(action, &[], Some(Downstream::Consumer(consumer)))
    }

    /// Only observational waits can be abandoned on a lost result pipe.
    /// After an interrupted exchange the caller must drop this connection.
    pub fn wait_bounded(
        &mut self,
        action: Action,
        consumer: BorrowedFd<'_>,
    ) -> io::Result<Outcome> {
        let millis = match action {
            Action::Wait { millis, .. }
            | Action::WaitExit { millis, .. }
            | Action::WaitOutput { millis, .. }
            | Action::Events { millis, .. } => millis,
            _ => return Err(io::ErrorKind::InvalidInput.into()),
        };
        self.exchange(
            action,
            &[],
            (millis != 0).then_some(Downstream::Consumer(consumer)),
        )
    }

    pub fn call(&mut self, action: Action, bytes: &[u8]) -> io::Result<Outcome> {
        self.exchange(action, bytes, None)
    }

    fn exchange(
        &mut self,
        action: Action,
        bytes: &[u8],
        downstream: Option<Downstream<'_>>,
    ) -> io::Result<Outcome> {
        let follow = matches!(
            action,
            Action::Follow { .. } | Action::FollowEvents { .. } | Action::FollowPressure { .. }
        );
        if !self.channel.supports(&action) {
            return Ok(Outcome::Refused(Refusal::Unsupported));
        }
        let expected = match action {
            Action::Input(i) => i.length as usize,
            _ => 0,
        };
        if bytes.len() != expected || expected > INPUT_MAX {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        self.call = self.call.next().map_err(invalid)?;
        self.channel.send(&Request {
            call_id: self.call,
            action,
        })?;
        self.channel.stream.write_all(bytes)?;
        if follow || downstream.is_some() {
            wait_readable(
                &self.channel.stream,
                downstream,
                (!follow).then(|| Instant::now() + Duration::from_secs(10)),
            )?;
        }
        self.channel.reply(self.call)
    }
}

impl Channel {
    fn reply(&mut self, call: Revision) -> io::Result<Outcome> {
        let mut response: Response = self.receive()?;
        if response.call_id != call {
            return Err(invalid(Refusal::Stale));
        }
        if let Outcome::Viewport(cut) = &mut response.outcome {
            cut.validate().map_err(invalid)?;
            if let Some(update) = &cut.images
                && !self.wants_images()
                && !(matches!(update, ImageUpdate::Omitted)
                    && self.methods.iter().any(|m| m == "viewport.image_notice"))
            {
                return Err(invalid(Refusal::Unsupported));
            }
            cut.packets.reserve(cut.lengths.len());
            for &length in &cut.lengths {
                let mut row = vec![0; length as usize];
                self.stream.read_exact(&mut row)?;
                cut.packets.push(Arc::new(row));
            }
            if let Some(ImageUpdate::Draw(scene)) = &mut cut.images {
                for source in &mut scene.sources {
                    let len = source.bytes().map_err(invalid)?;
                    let body = Arc::make_mut(&mut source.pixels);
                    body.resize(len, 0);
                    self.stream.read_exact(body)?;
                }
            }
        }
        Ok(response.outcome)
    }
}
