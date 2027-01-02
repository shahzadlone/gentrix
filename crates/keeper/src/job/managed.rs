//! A separate instance of this executable owns the PTY, parser and grants.
//! Another, independently budgeted scope execs the requested program. No
//! workload argv is sent to the unit manager and no socket is published.
mod oomd;
use super::*;
use crate::events::Feed;
use gentrix_local::{
    OwnerPipe,
    memory::{GroupId, OomWatch, Scan},
    scope,
};
use serde::{Deserialize, Serialize};
use std::{
    os::{fd::AsFd, unix::process::CommandExt},
    process::{Child, Stdio},
};

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Setup {
    target: Target,
    task: TaskId,
    launch: Launch,
    budget: MemoryBudget,
    keeper: GroupId,
}

#[derive(Serialize, Deserialize)]
struct Workload {
    setup: Setup,
    owner: GroupId,
}

#[derive(Serialize, Deserialize)]
struct Ready {
    pid: u32,
    placement: ManagedPlacement,
    owner_invocation: Option<InvocationId>,
    work_invocation: Option<InvocationId>,
}

#[derive(Serialize, Deserialize)]
struct Release {
    target: Target,
}
#[derive(Serialize, Deserialize)]
struct Started {
    success: bool,
}

#[derive(Serialize, Deserialize)]
struct Request {
    id: Revision,
    order: Order,
}

#[derive(Serialize, Deserialize)]
struct Notice {
    program: Option<Program>,
    frame: Revision,
    parsed: Revision,
    bells: Revision,
    eof: bool,
    exited: bool,
}

pub(super) struct Remote {
    pub(super) placement: ManagedPlacement,
    connection: Mutex<Option<(OwnerPipe, Revision)>>,
}

impl Remote {
    pub(super) fn call(&self, order: Order, bytes: &[u8]) -> Result<Outcome, Refusal> {
        let mut state = self.connection.lock().unwrap();
        let (pipe, id) = state.as_mut().ok_or(Refusal::Offline)?;
        *id = id.next()?;
        let request = Request { id: *id, order };
        match pipe.call(*id, &request, bytes) {
            Ok(outcome) => Ok(outcome),
            Err(_) => {
                // A lost write receipt must never leave a reusable stream.
                *state = None;
                // A lost observation has no ambiguous side effect. Unknown
                // closes the node stream, stranding unrelated task reads.
                Err(match request.order {
                    Order::CheckPark
                    | Order::Viewport { .. }
                    | Order::Client(
                        Action::Wait { .. }
                        | Action::WaitExit { .. }
                        | Action::WaitOutput { .. }
                        | Action::Retention { .. }
                        | Action::Watch { .. }
                        | Action::Capture { .. }
                        | Action::History { .. }
                        | Action::Link(_)
                        | Action::Reports { .. }
                        | Action::ReportTimeline { .. }
                        | Action::ProgramEvidence { .. }
                        | Action::Reporter { .. }
                        | Action::BlockedReports { .. }
                        | Action::Marked { .. }
                        | Action::Controls { .. }
                        | Action::PasteStatus { .. },
                    ) => Refusal::Offline,
                    _ => Refusal::Unknown,
                })
            }
        }
    }
}

fn owner_name(run: RunId) -> String {
    format!("gentrix-owner-{run}.scope")
}
fn workload_name(run: RunId) -> String {
    format!("gentrix-work-{run}.scope")
}
fn invalid() -> io::Error {
    io::ErrorKind::InvalidData.into()
}

// This guard is for the exact, unreaped child we just spawned. In
// particular, it cannot signal a guessed group, an agent or its peers.
struct Supervisor(Child);
impl Drop for Supervisor {
    fn drop(&mut self) {
        if let Ok(None) = self.0.try_wait() {
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }
}

fn prepare(setup: &Setup) -> io::Result<(Supervisor, OwnerPipe, OwnerPipe, Ready, Arc<File>)> {
    let (mut control, input) = OwnerPipe::pair()?;
    let (notices, output) = OwnerPipe::pair()?;
    let run = setup.target.run;
    let supervisor = Supervisor(
        scope::supervisor(&owner_name(run), run)?
            .arg("--pty-owner")
            .current_dir(&setup.launch.cwd)
            .stdin(input)
            .stdout(output)
            .stderr(Stdio::null())
            .spawn()?,
    );
    control.send(setup)?;
    let ready: Ready = control.receive()?;
    let placement = ready.placement;
    if placement.owner_pid != supervisor.0.id() || placement.requested != setup.budget {
        return Err(invalid());
    }
    let handle = pid_handle(ready.pid)?;
    let mut scan = Scan::default();
    let owner = (placement.owner_device, placement.owner_inode);
    let work = (placement.device, placement.inode);
    if scan.levels(placement.owner_pid).ok_or_else(invalid)?[0] != owner
        || scan.levels(ready.pid).ok_or_else(invalid)?[0] != work
        || owner == work
        || [owner, work].contains(&setup.keeper)
    {
        return Err(invalid());
    }
    Ok((supervisor, control, notices, ready, handle))
}

pub(crate) fn start(
    target: Target,
    task: TaskId,
    launch: Launch,
    budget: MemoryBudget,
    feed: Arc<Feed>,
) -> Result<(Job, mpsc::Sender<()>), Refusal> {
    let keeper = Scan::default()
        .levels(std::process::id())
        .ok_or(Refusal::LaunchFailed)?[0];
    let setup = Setup {
        target,
        task,
        launch,
        budget,
        keeper,
    };
    let (supervisor, mut control, notices, ready, handle) =
        prepare(&setup).map_err(|_| Refusal::LaunchFailed)?;
    let (start, published) = mpsc::channel();
    let done = Arc::new(Watch::default());
    let notify = done.clone();
    let pidfd = Arc::downgrade(&handle);
    let ready_ms = crate::desk::clock().ok();
    let placement = ready.placement;
    let owner_watch = ready_ms.and_then(|at| {
        OomWatch::pin(
            placement.owner_pid,
            &owner_name(target.run),
            (placement.owner_device, placement.owner_inode),
            ready.owner_invocation,
            at,
        )
        .map(oomd::Scope::register)
    });
    let work_watch = ready_ms.and_then(|at| {
        OomWatch::pin(
            ready.pid,
            &workload_name(target.run),
            (placement.device, placement.inode),
            ready.work_invocation,
            at,
        )
        .map(oomd::Scope::register)
    });
    thread::Builder::new()
        .name("pty-supervisor".into())
        .spawn(move || {
            if published.recv().is_ok() {
                observe(
                    notices,
                    target,
                    &feed,
                    &notify,
                    ready_ms,
                    owner_watch,
                    (work_watch, &handle),
                );
            }
            drop(handle);
            drop(supervisor);
        })
        .map_err(|_| Refusal::LaunchFailed)?;
    // Neither child may exec the requested program until placement,
    // process handles and the supervisory thread are all established.
    control
        .send(&Release { target })
        .map_err(|_| Refusal::Unknown)?;
    let started: Started = control.receive().map_err(|_| Refusal::Unknown)?;
    if !started.success {
        return Err(Refusal::LaunchFailed);
    }
    Ok((
        Job {
            target,
            task,
            purpose: setup.launch.purpose,
            starting: setup.launch.cwd,
            directory: None,
            scratch: None,
            parked: RwLock::new(false),
            pid: ready.pid,
            pidfd,
            emergency: Mutex::new(None),
            done,
            dispatch: Dispatch::Managed(Box::new(Remote {
                placement: ready.placement,
                connection: Mutex::new(Some((control, Revision(0)))),
            })),
        },
        start,
    ))
}

// memory.events notifications can be coalesced past cgroup removal.
// Take the final counter sample at pidfd readiness, before the owner has
// necessarily reaped or reported an exit. Only its wait can establish -9.
fn next_notice(
    notices: &mut OwnerPipe,
    work: Option<&oomd::Scope>,
    pidfd: &File,
    sampled: &mut Option<Option<Revision>>,
) -> io::Result<Notice> {
    let fd = |fd| libc::pollfd {
        fd,
        events: libc::POLLIN,
        revents: 0,
    };
    if let Some(scope) = work
        && sampled.is_none()
    {
        loop {
            let mut fds = [fd(notices.as_fd().as_raw_fd()), fd(pidfd.as_raw_fd())];
            // SAFETY: the socket and leader pidfd stay borrowed throughout poll.
            if unsafe { libc::poll(fds.as_mut_ptr(), fds.len() as _, -1) } < 0 {
                let error = io::Error::last_os_error();
                if error.kind() == io::ErrorKind::Interrupted {
                    continue;
                }
                return Err(error);
            }
            if fds[1].revents != 0 {
                *sampled = Some(scope.watch.kernel_delta());
                break;
            }
            if fds[0].revents != 0 {
                return notices.receive();
            }
        }
    }
    notices.next_record()
}

fn observe(
    mut notices: OwnerPipe,
    target: Target,
    feed: &Feed,
    done: &Watch,
    mut last_contact_ms: Option<Revision>,
    owner: Option<Arc<oomd::Scope>>,
    (mut work, pidfd): (Option<Arc<oomd::Scope>>, &File),
) {
    let mut observed = None;
    let mut sampled = None;
    while let Ok(notice) = next_notice(&mut notices, work.as_deref(), pidfd, &mut sampled) {
        last_contact_ms = crate::desk::clock().ok();
        if let Some(mut program) = notice.program {
            if program.target != target {
                break;
            }
            if let Some(code) = program.exit
                && let Some(scope) = work.take()
                && code == -libc::SIGKILL
            {
                observed = scope.finish(sampled.unwrap_or_else(|| scope.watch.kernel_delta()));
            }
            program.workload_oom = observed;
            feed.program(program);
        }
        done.lock().unwrap().publish(
            notice.frame,
            notice.parsed,
            notice.bells,
            notice.exited,
            notice.eof,
        );
    }
    let owner_oom = owner.and_then(|scope| scope.finish(scope.watch.kernel_delta()));
    let observed_ms = crate::desk::clock().ok();
    feed.owner_lost(
        target,
        OwnerLoss {
            last_contact_ms,
            observed_ms,
            owner_oom,
        },
    );
    done.lock().unwrap().disconnect();
}

fn publish(mut notices: OwnerPipe, rx: mpsc::Receiver<Option<Program>>, done: Arc<Watch>) {
    while let Ok(program) = rx.recv() {
        let progress = done.lock().unwrap();
        let notice = Notice {
            program,
            frame: progress.frame,
            parsed: progress.parsed,
            bells: progress.bells,
            exited: progress.exited,
            eof: progress.eof,
        };
        drop(progress);
        if notices.send(&notice).is_err() {
            return;
        }
    }
}

/// Private PTY owner process. Only this process opens the PTY, reaps the
/// workload, runs the terminal, and owns writer/resize decisions.
pub(crate) fn serve() -> io::Result<()> {
    let mut control = OwnerPipe::inherited(io::stdin())?;
    let notices = OwnerPipe::inherited(io::stdout())?;
    let setup: Setup = control.receive()?;
    let target = setup.target;
    let run = target.run;
    let levels = Scan::default()
        .own_unit(&owner_name(run))
        .ok_or_else(invalid)?;
    if levels.len() < 2 || levels.contains(&setup.keeper) {
        return Err(invalid());
    }
    let owner = levels[0];
    let (master, slave) = Pty::pair(setup.launch.size, setup.launch.cell_pixels)?;
    let (mut release, input) = OwnerPipe::pair()?;
    let child = scope::command(
        &workload_name(run),
        &format!("Gentrix workload {run}"),
        setup.budget,
    )?
    .arg("--pty-exec")
    .stdin(input)
    .stdout(slave)
    .stderr(Stdio::null())
    .spawn()?;
    let pty = Pty::from_child(master, child);
    let request = Workload { setup, owner };
    release.send(&request)?;
    let mut ready: Ready = release.receive()?;
    ready.owner_invocation = std::env::var("INVOCATION_ID")
        .ok()
        .and_then(|id| id.parse().ok());
    if ready.pid != pty.pid() || ready.placement.owner_pid != std::process::id() {
        return Err(invalid());
    }
    // The desk's evictable packet budget is shared, not multiplied by
    // managed domains. Only retain the emulator's authoritative state here.
    crate::viewport::set_pressure(true);
    let (tx, rx) = mpsc::sync_channel(16);
    let (job, start) = Job::local(
        target,
        request.setup.task,
        request.setup.launch,
        Some(Reporter::Remote(tx)),
        Start::Managed(pty),
    )?;
    let done = job.done.clone();
    thread::Builder::new()
        .name("pty-updates".into())
        .spawn(move || publish(notices, rx, done))?;
    control.send(&ready)?;
    let commit: Release = control.receive()?;
    if commit.target != target {
        return Err(invalid());
    }
    release.send(&commit)?;
    let success = release.exec_closed()?;
    control.send(&Started { success })?;
    if !success {
        return Ok(());
    }
    drop(release);
    start.send(()).map_err(|_| invalid())?;
    let mut prior = Revision(0);
    loop {
        let Request { id, order } = control.next_record()?;
        if prior.next().map_err(|_| invalid())? != id {
            return Err(invalid());
        }
        prior = id;
        let bytes = match &order {
            Order::Client(Action::Input(input)) => control.input(input.length)?,
            _ => Vec::new(),
        };
        let outcome = job.submit(order, bytes).unwrap_or_else(Outcome::Refused);
        control.respond(id, outcome)?;
    }
}

/// Private pre-exec verifier. Stdin is the release socket; stdout is the
/// newly opened slave. Restore all three terminal fds only for the guest.
pub(crate) fn execute() -> io::Result<()> {
    let mut control = OwnerPipe::inherited(io::stdin())?;
    let Workload { setup, owner } = control.receive()?;
    let Setup {
        target,
        task,
        launch,
        budget,
        keeper,
    } = setup;
    launch.validate().map_err(|_| invalid())?;
    let name = workload_name(target.run);
    let (device, inode) = scope::verify(&name, budget, &[keeper, owner])?;
    let terminal = io::stdout().as_fd().try_clone_to_owned()?;
    let mut command = Pty::program(
        &launch.program,
        &launch.args,
        std::path::Path::new("."),
        task,
    );
    command.stdin(terminal.try_clone()?).stderr(terminal);
    // SAFETY: getppid takes no arguments; the inherited socket was bound
    // to this same parent and its identity is checked again at release.
    let owner_pid = unsafe { libc::getppid() } as u32;
    control.send(&Ready {
        pid: std::process::id(),
        owner_invocation: None,
        work_invocation: std::env::var("INVOCATION_ID")
            .ok()
            .and_then(|id| id.parse().ok()),
        placement: ManagedPlacement {
            owner_pid,
            owner_device: owner.0,
            owner_inode: owner.1,
            device,
            inode,
            requested: budget,
        },
    })?;
    let commit: Release = control.receive()?;
    if commit.target != target
        || scope::verify(&name, budget, &[keeper, owner]).ok() != Some((device, inode))
    {
        control.send(&Started { success: false })?;
        return Err(invalid());
    }
    let error = command.exec();
    control.send(&Started { success: false })?;
    Err(error)
}
