mod desk;
use desk::State;
mod edge;
mod emergency;
mod end;
mod events;
mod job;
mod memory;
mod paste;
mod power;
mod pressure;
mod process;
mod pty;
mod sd_bus;
mod temporary;
mod viewport;
use gentrix_core::{Phase, Reservation};
use gentrix_local::{Channel, Listener, Service, digest, nonce};
use gentrix_protocol::*;
use job::Job;
use std::{
    collections::BTreeMap,
    fs, io,
    sync::{
        Arc, Mutex,
        atomic::{AtomicUsize, Ordering},
    },
};

enum Approval {
    Edit(end::Review),
    Emergency(Box<emergency::Challenge>),
}
struct Keeper {
    instance: Instance,
    started: std::time::Instant,
    state: Mutex<State>,
    feed: Arc<events::Feed>,
    power: power::Control,
    pressure: pressure::Monitor,
}
fn result(phase: Phase) -> Result<Outcome, Refusal> {
    match phase {
        Phase::Opened(t) => Ok(Outcome::Opened(t)),
        Phase::Failed => Err(Refusal::LaunchFailed),
        Phase::Unknown => Err(Refusal::Unknown),
        Phase::Reserved | Phase::Dispatched => Err(Refusal::Busy),
        Phase::Cancelled => Err(Refusal::Cancelled),
    }
}
impl Keeper {
    fn fresh_job(&self) -> Result<(TaskId, Target), Refusal> {
        let id = || nonce().map_err(|_| Refusal::Offline);
        let task = TaskId::new(id()?).unwrap();
        let target = Target {
            instance: self.instance,
            pane: PaneId::new(id()?).unwrap(),
            occupant: Revision(1),
            run: RunId::new(id()?).unwrap(),
            attempt: AttemptId::new(id()?).unwrap(),
        };
        Ok((task, target))
    }
    fn open(&self, action: Action) -> Result<Outcome, Refusal> {
        if let Action::Allocation { request, check } = &action {
            request.validate()?;
            if request.launch.instance != self.instance {
                return Err(Refusal::Stale);
            }
            if *check {
                let operation = request.launch.operation;
                if let Some(project) = &request.project {
                    gentrix_local::project::pin(project)?;
                }
                if let Some(directory) = request.directory {
                    gentrix_local::project::pin_directory(&request.launch.cwd, directory)?;
                }
                let state = self.state.lock().unwrap();
                if state.previous(operation, None).is_some() {
                    return Err(Refusal::Conflict);
                }
                state.check_allocation(
                    request.layout,
                    request.origin,
                    request.space,
                    request.placement,
                )?;
                if let Some(placement) = request.placement {
                    state
                        .check_binding(placement.anchor, request.project.as_ref().map(|p| p.id))?;
                }
                return Ok(Outcome::Unreserved {
                    operation,
                    instance: self.instance,
                });
            }
        }
        let fingerprint = digest(&action);
        let initial = matches!(action, Action::Initialize(_));
        let managed = match &action {
            Action::OpenManaged { budget, .. } => {
                budget.validate()?;
                Some(*budget)
            }
            Action::Allocation { request, .. } => request.budget,
            _ => None,
        };
        let (allocation, directory, scratch) = match &action {
            Action::Allocation { request, .. } => (
                Some((request.layout, request.origin, request.space)),
                request.directory,
                request.scratch,
            ),
            Action::ProgramTab {
                layout,
                space,
                directory,
                ..
            } => (
                Some((*layout, ShellOrigin::Manual, *space)),
                Some(*directory),
                None,
            ),
            Action::ProgramSplit(request) => {
                request.validate()?;
                (
                    Some((request.layout, ShellOrigin::Manual, request.space)),
                    Some(request.directory),
                    None,
                )
            }
            _ => (None, None, None),
        };
        let mut version = None;
        let (mut launch, placement, destination, project) = match action {
            Action::Allocation { request, .. } => {
                let Allocation {
                    launch,
                    placement,
                    space,
                    project,
                    ..
                } = *request;
                (launch, placement, Some(space), project)
            }
            Action::Open(launch) | Action::Initialize(launch) => (launch, None, None, None),
            Action::OpenIn { launch, space } => (launch, None, Some(space), None),
            Action::ProgramTab {
                launch,
                space,
                executable,
                ..
            } => {
                version = Some(executable);
                (launch, None, Some(space), None)
            }
            Action::ProgramSplit(request) => {
                let ProgramSplit {
                    launch,
                    space,
                    placement,
                    project,
                    executable,
                    ..
                } = *request;
                version = Some(executable);
                (launch, Some(placement), Some(space), project)
            }
            Action::OpenManaged { launch, space, .. } => (launch, None, space, None),
            Action::OpenProject {
                launch,
                space,
                project,
            } => (launch, None, Some(space), Some(project)),
            Action::Split { launch, placement } => (launch, Some(placement), None, None),
            Action::SplitProject {
                launch,
                placement,
                project,
            } => (launch, Some(placement), None, Some(project)),
            _ => unreachable!(),
        };
        launch.validate()?;
        if launch.instance != self.instance {
            return Err(Refusal::Stale);
        }
        let operation = launch.operation;
        let (task, target) = self.fresh_job()?;
        let tab = match placement {
            Some(p) => p.tab,
            None => TabId::new(nonce().map_err(|_| Refusal::Offline)?).unwrap(),
        };
        let space = {
            let mut state = self.state.lock().unwrap();
            if let Some(prior) = state.previous(operation, Some(fingerprint)) {
                return prior;
            }
            if let Some((layout, origin, space)) = allocation {
                state.check_allocation(layout, origin, space, placement)?;
            }
            if initial
                && (!state.operations.is_empty()
                    || !state.layout.spaces.is_empty()
                    || !state.temporary.is_empty())
            {
                return Err(Refusal::Conflict);
            }
            state.reserve(
                operation,
                fingerprint,
                (tab, target.pane),
                placement,
                destination,
                project.as_ref().map(|p| p.id),
            )?
        };
        {
            let mut state = self.state.lock().unwrap();
            if let Err(e) = state.operations.get_mut(&operation).unwrap().dispatch() {
                state.release(tab);
                return Err(e);
            }
        }
        // No global lock spans exec, PTY setup, or terminal communication.
        let size = launch.size;
        let job = (|| {
            // Keep the exact directory open until the child has crossed exec.
            // A rename after verification cannot redirect current_dir.
            let pinned = if let Some(p) = &project {
                gentrix_local::project::pin(p).map(Some)
            } else {
                directory
                    .map(|expected| gentrix_local::project::pin_directory(&launch.cwd, expected))
                    .transpose()
            }
            .map_err(|_| Refusal::LaunchFailed)?;
            let starting = pinned.as_ref().map(|file| {
                std::mem::replace(&mut launch.cwd, gentrix_local::project::descriptor(file))
            });
            let (mut job, start) = match managed {
                Some(budget) => {
                    job::managed::start(target, task, launch, budget, self.feed.clone())
                }
                None => Job::start(target, task, launch, Some(self.feed.clone()), version)
                    .map_err(|_| Refusal::LaunchFailed),
            }?;
            // The descriptor is only an exec mechanism, not the user's path.
            if let Some(path) = starting {
                job.starting = path;
                job.directory = directory;
                job.scratch = scratch;
            }
            Ok((job, start))
        })();
        let mut state = self.state.lock().unwrap();
        state.release(tab);
        // A lost acknowledgement after release cannot become a definitive
        // failed launch receipt. Keep its original reservation unresolved.
        let reservation = state.operations.get_mut(&operation).unwrap();
        if matches!(job, Err(Refusal::Unknown)) {
            reservation.lose_receipt()?;
            return Err(Refusal::Unknown);
        }
        reservation.finish(job.is_ok().then_some(target))?;
        if let Ok((job, start)) = job {
            state.place(tab, placement, space, project.map(|p| p.id), job);
            self.feed.publish(
                tab,
                Activity::Opened {
                    operation,
                    revision: placement.map_or(Revision(1), |p| Revision(p.expected.0 + 1)),
                    task,
                    space,
                    split: placement.map(|p| (p.anchor.pane, p.side)),
                    program: Program {
                        target,
                        size,
                        exit: None,
                        eof: false,
                        owner_loss: None,
                        workload_oom: None,
                    },
                },
            );
            // An immediately exiting child must still follow its open event.
            let _ = start.send(());
            Ok(Outcome::Opened(target))
        } else {
            Err(Refusal::LaunchFailed)
        }
    }
    fn job(&self, t: Target) -> Result<Arc<Job>, Refusal> {
        if t.instance != self.instance {
            return Err(Refusal::Stale);
        }
        let state = self.state.lock().unwrap();
        let job = state
            .jobs
            .get(&t.pane)
            .or_else(|| state.temporary.job(t.pane))
            .ok_or(Refusal::Missing)?;
        if job.target != t {
            return Err(Refusal::Stale);
        }
        Ok(job.clone())
    }
    fn run(&self, mut channel: Channel, clients: &AtomicUsize) -> io::Result<()> {
        channel.accept_node(self.instance)?;
        // Only the node's lifecycle feed can stay outside the PTY command
        // budget. Charge a channel on its first other request, before any
        // effect, and keep the slot through ConnectionView's final detach.
        struct Slot<'a>(&'a AtomicUsize);
        impl Drop for Slot<'_> {
            fn drop(&mut self) {
                self.0.fetch_sub(1, Ordering::Relaxed);
            }
        }
        let mut slot = None;
        let mut attached = ConnectionView(None);
        let mut review = None;
        loop {
            let (request, bytes) = channel.next_request()?;
            if slot.is_none()
                && !matches!(
                    request.action,
                    Action::KeeperWitness {} | Action::Observe { .. } | Action::FollowEvents { .. }
                )
            {
                if clients
                    .try_update(Ordering::Relaxed, Ordering::Relaxed, |n| {
                        (n < gentrix_local::CONNECTION_LIMIT).then_some(n + 1)
                    })
                    .is_err()
                {
                    channel.respond(request.call_id, Outcome::Refused(Refusal::Busy))?;
                    continue;
                }
                slot = Some(Slot(clients));
            }
            let response = self
                .handle(
                    &channel,
                    &mut attached.0,
                    &mut review,
                    request.action,
                    bytes,
                )
                .unwrap_or_else(Outcome::Refused);
            channel.respond(request.call_id, response)?;
        }
    }
    fn handle(
        &self,
        channel: &Channel,
        attached: &mut Option<Attachment>,
        review: &mut Option<Approval>,
        action: Action,
        bytes: Vec<u8>,
    ) -> Result<Outcome, Refusal> {
        let view = match action {
            Action::KeeperCapacity {} => {
                return Ok(Outcome::KeeperCapacity(self.state.lock().unwrap().usage()));
            }
            Action::Components {} => {
                return Ok(Outcome::Components {
                    node: None,
                    keeper: Some(RunningService {
                        version: env!("CARGO_PKG_VERSION").into(),
                        protocol: VERSION,
                        uptime_seconds: Revision(self.started.elapsed().as_secs()),
                    }),
                });
            }
            Action::Describe {}
            | Action::GentsAdapter {}
            | Action::GentsRuntime {}
            | Action::GentsContinuation(_)
            | Action::GentsList {}
            | Action::GentsShow(_)
            | Action::GentsLink { .. }
            | Action::GentsLinked { .. }
            | Action::TaskReferences { .. }
            | Action::GentsSessionLinks(_)
            | Action::GentsLinkCheck { .. }
            | Action::GentsRequestCheck(_)
            | Action::GentsOrigin(_)
            | Action::SaveFolder { .. }
            | Action::SavedFolder { .. }
            | Action::GentsRequests { .. }
            | Action::GentsInbox {}
            | Action::GentsQuestions(_)
            | Action::GentsQuestion(_)
            | Action::GentsQuestionState(_)
            | Action::GentsQueue(_)
            | Action::GentsReorder { .. }
            | Action::GentsMessage(_)
            | Action::GentsReply(_)
            | Action::GentsUsage(_)
            | Action::GentsTools(_)
            | Action::Projects {}
            | Action::ReviewProject { .. }
            | Action::ReviewRelocation { .. }
            | Action::RelocateProject(_)
            | Action::CreateFile { .. }
            | Action::AdoptProject { .. } => return Err(Refusal::Unsupported),
            Action::ViewportCache {} => return Ok(Outcome::ViewportCache(viewport::usage())),
            Action::Follow { target, after } => {
                // No indefinitely sleeping stream may own an attachment.
                if attached.is_some() {
                    return Err(Refusal::Busy);
                }
                return self.job(target)?.follow(channel, after);
            }
            Action::Observe { tab } => return self.observe(tab),
            Action::Events { after, millis } => {
                return self.events(after, edge::Wait::bounded(channel, millis)?);
            }
            Action::Power { instance, change } => return self.power(instance, change),
            Action::Report { ref update, .. } => {
                return self.job(update.target)?.request(action, bytes);
            }
            Action::AdmitBuild(request) => return self.admit_build(request),
            Action::BuildGate { instance, change } => {
                if instance != self.instance {
                    return Err(Refusal::Stale);
                }
                return Ok(Outcome::BuildGate {
                    instance,
                    gate: self.pressure.build_gate(change)?,
                });
            }
            Action::FollowPressure { instance, after } => {
                if attached.is_some() {
                    return Err(Refusal::Busy);
                }
                if instance != self.instance {
                    return Err(Refusal::Stale);
                }
                return self.pressure.follow(instance, after, channel);
            }
            Action::FollowEvents { after } => {
                if attached.is_some() {
                    return Err(Refusal::Busy);
                }
                return self.events(after, edge::Wait::Change(channel));
            }
            Action::CreateSpace { .. } => return self.create(action),
            Action::RenameSpace { .. } => return self.rename(action),
            Action::MoveTabs(_) => return self.move_group(action),
            Action::TransferPane(request) => return self.transfer(request),
            Action::PromoteScratch { .. } => return self.promote(action),
            Action::ParkTabs(_) => return self.park_group(action),
            Action::Temporaries {} => {
                let state = self.state.lock().unwrap();
                return Ok(Outcome::Temporaries(state.temporary.inventory()));
            }
            Action::TemporaryOpen { .. } => return self.open_temporary(action),
            Action::Open(_)
            | Action::OpenManaged { .. }
            | Action::Allocation { .. }
            | Action::OpenIn { .. }
            | Action::ProgramTab { .. }
            | Action::ProgramSplit(_)
            | Action::OpenProject { .. }
            | Action::SplitProject { .. }
            | Action::Initialize(_)
            | Action::Split { .. } => {
                return self.open(action);
            }
            Action::ReviewEmergency(scope) => {
                *review = None;
                let (challenge, preview) = self.review_emergency(scope)?;
                *review = Some(Approval::Emergency(Box::new(challenge)));
                return Ok(preview);
            }
            Action::EmergencyStop { review: id } => {
                let Some(Approval::Emergency(challenge)) = review.take() else {
                    return Err(Refusal::Denied);
                };
                return self.emergency_stop(*challenge, id);
            }
            Action::InspectEmergency {
                keeper,
                pane,
                review,
            } => {
                return self.inspect_emergency(keeper, pane, review);
            }
            Action::ReviewArrangement {
                tab,
                expected,
                direction,
            } => {
                return self
                    .state
                    .lock()
                    .unwrap()
                    .review_arrangement(tab, expected, direction);
            }
            Action::ReviewEnd {
                tab,
                expected,
                hold,
            } => {
                *review = None;
                return self.review_end(tab, expected, ReviewScope::Parked(hold), review);
            }
            Action::ReviewStop {
                tab,
                expected,
                pane,
            } => {
                *review = None;
                return self.review_end(tab, expected, ReviewScope::Job(pane), review);
            }
            Action::ReviewClose {
                tab,
                expected,
                pane,
            } => {
                *review = None;
                return self.review_end(tab, expected, ReviewScope::Finished(pane), review);
            }
            Action::Edit(request) => {
                let prior = match review.take() {
                    Some(Approval::Edit(prior)) => Some(prior),
                    _ => None,
                };
                return self.change(request, prior);
            }
            Action::Tabs {} => {
                let state = self.state.lock().unwrap();
                return Ok(Outcome::Tabs {
                    layout: state.layout.clone(),
                    unavailable: self.feed.unavailable(|program| *program),
                    now_ms: desk::clock()?,
                });
            }
            Action::KeeperWitness {} => {
                return Ok(Outcome::KeeperWitness(self.state.lock().unwrap().witness()));
            }
            Action::Storage {}
            | Action::Footprint {}
            | Action::Capacity {}
            | Action::Saved {}
            | Action::Interrupted(_)
            | Action::EarlierLayouts {}
            | Action::EarlierLayout { .. }
            | Action::EarlierEvidence(_)
            | Action::FindRecovery(_)
            | Action::FindRecoveryTarget(_)
            | Action::Journal {}
            | Action::Receipt { .. }
            | Action::Pending {} => {
                return Err(Refusal::Unsupported);
            }
            Action::Inspect { operation } => {
                return self
                    .state
                    .lock()
                    .unwrap()
                    .previous(operation, None)
                    .unwrap_or(Err(Refusal::Missing));
            }
            Action::Cancel { operation } => {
                self.state
                    .lock()
                    .unwrap()
                    .operations
                    .get_mut(&operation)
                    .ok_or(Refusal::Missing)?
                    .cancel()?;
                return Ok(Outcome::Accepted {});
            }
            Action::Destinations {} => {
                // Live-only labels and bindings describe one cut. Never copy
                // purposes into the checkpoint or attach a terminal to search.
                let state = self.state.lock().unwrap();
                let purposes = state
                    .jobs
                    .values()
                    .filter_map(|job| job.purpose.as_ref().map(|label| (job.task, label.clone())))
                    .collect();
                return Ok(Outcome::Destinations {
                    layout: Box::new(state.layout.clone()),
                    purposes,
                    unavailable: self.feed.unavailable(|program| program.target.run),
                });
            }
            Action::Resolve(selector) => {
                let location = self.state.lock().unwrap().resolve(selector)?;
                return Ok(Outcome::Located(Box::new(location)));
            }
            Action::Pressure { target } => {
                let job = target.map(|t| self.job(t)).transpose()?;
                return self
                    .pressure
                    .report(self.instance, job.as_deref())
                    .map(Box::new)
                    .map(Outcome::Pressure);
            }
            Action::Memory { target } => {
                let job = target.map(|t| self.job(t)).transpose()?;
                return memory::observe(self, job.as_deref())
                    .map(Box::new)
                    .map(Outcome::Memory);
            }
            Action::StartingFolder { task, target } | Action::ScratchFolder { task, target } => {
                // Temporary PTYs have no desk task and use private descriptors.
                let state = self.state.lock().unwrap();
                let job = state.jobs.get(&target.pane).ok_or(Refusal::Missing)?;
                if job.target != target || job.task != task {
                    return Err(Refusal::Stale);
                }
                if matches!(action, Action::ScratchFolder { .. }) {
                    let folder = job
                        .scratch
                        .zip(job.directory)
                        .map(|(operation, directory)| {
                            Box::new(ScratchFolder {
                                operation,
                                directory,
                                starting: job.starting.clone(),
                            })
                        });
                    return Ok(Outcome::ScratchFolder {
                        task,
                        target,
                        folder,
                    });
                }
                return Ok(Outcome::StartingFolder {
                    task,
                    target,
                    starting: job.starting.clone(),
                });
            }
            Action::ProgramEvidence {
                target,
                screen: true,
            } => {
                return process::screen_hint(self.job(target)?.as_ref());
            }
            Action::Processes { target } | Action::Resources { target } => {
                let job = self.job(target)?;
                return process::observe(&job, matches!(action, Action::Resources { .. }))
                    .map(Box::new)
                    .map(Outcome::Processes);
            }
            Action::List {} => {
                let jobs: Vec<_> = self.state.lock().unwrap().jobs.values().cloned().collect();
                let mut live = Vec::with_capacity(jobs.len());
                let mut unavailable = Vec::new();
                for job in jobs {
                    match job.status() {
                        Ok(status) => live.push(status),
                        Err(Refusal::Offline | Refusal::Unknown) if job.managed().is_some() => {
                            unavailable.push(job.target)
                        }
                        Err(reason) => return Err(reason),
                    }
                }
                return Ok(if unavailable.is_empty() {
                    Outcome::Inventory(live)
                } else {
                    Outcome::PartialInventory { live, unavailable }
                });
            }
            Action::Attach { target } => {
                if attached.is_some() {
                    return Err(Refusal::Busy);
                }
                let job = self.job(target)?;
                let outcome = job.request(action, bytes)?;
                if let Outcome::Attached { view, .. } = outcome {
                    *attached = Some(Attachment { job, view });
                }
                return Ok(outcome);
            }
            Action::Wait { target, .. }
            | Action::WaitExit { target, .. }
            | Action::WaitOutput { target, .. }
            | Action::Watch { target, .. }
            | Action::Viewport { target, .. } => return self.job(target)?.wait(channel, action),
            Action::Controls { target }
            | Action::PasteStatus { target }
            | Action::AcknowledgePaste { target, .. }
            | Action::Capture { target }
            | Action::Reports { target }
            | Action::ReportTimeline { target }
            | Action::ProgramEvidence {
                target,
                screen: false,
            }
            | Action::Reporter { target }
            | Action::BlockedReports { target }
            | Action::Link(LinkCell { target, .. })
            | Action::Marked { target, .. }
            | Action::History { target, .. }
            | Action::Retention { target }
            | Action::ReleaseCache(CachePin { target, .. }) => {
                return self.job(target)?.request(action, bytes);
            }
            Action::Detach { view } => {
                if attached.as_ref().is_none_or(|a| a.view != view) {
                    return Err(Refusal::Denied);
                }
                // Only the PTY owner can confirm that it fenced the grants.
                return attached.take().unwrap().detach();
            }
            Action::Grant { view, .. }
            | Action::Release { view, .. }
            | Action::Resize { view, .. }
            | Action::Maintain { view, .. }
            | Action::Input(Input { view, .. }) => view,
        };
        let binding = attached
            .as_ref()
            .filter(|a| a.view == view)
            .ok_or(Refusal::Denied)?;
        binding.job.request(action, bytes)
    }
}
struct Attachment {
    job: Arc<Job>,
    view: ViewId,
}
impl Attachment {
    fn detach(self) -> Result<Outcome, Refusal> {
        self.job
            .request(Action::Detach { view: self.view }, Vec::new())
    }
}
struct ConnectionView(Option<Attachment>);
impl Drop for ConnectionView {
    fn drop(&mut self) {
        if let Some(binding) = self.0.take() {
            let _ = binding.detach();
        }
    }
}
fn main() -> io::Result<()> {
    match std::env::args().nth(1).as_deref() {
        Some("--pty-owner") => return job::managed::serve(),
        Some("--pty-exec") => return job::managed::execute(),
        Some(_) => return Err(io::ErrorKind::InvalidInput.into()),
        None => (),
    }
    let started = std::time::Instant::now();
    let socket = Listener::bind(Service::Keeper)?;
    let boot = fs::read_to_string("/proc/sys/kernel/random/boot_id")?
        .trim()
        .replace('-', "")
        .parse()
        .map_err(io::Error::other)?;
    let instance = Instance {
        boot,
        keeper: KeeperId::new(nonce()?).unwrap(),
    };
    let keeper = Arc::new(Keeper {
        instance,
        started,
        state: Mutex::new(State::new(instance, SpaceId::new(nonce()?).unwrap())),
        feed: Arc::default(),
        power: power::Control::default(),
        pressure: pressure::Monitor::default(),
    });
    keeper.feed.start_reviews()?;
    pressure::start(&keeper)?;
    println!("gentrix-keeper ready");
    let clients = AtomicUsize::new(0);
    socket.serve(move |channel| keeper.run(channel, &clients))
}
