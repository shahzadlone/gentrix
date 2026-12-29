mod job;
mod pty;
use gentrix_core::{Phase, Reservation};
use gentrix_local::{Channel, Listener, Service, digest, nonce};
use gentrix_protocol::*;
use job::Job;
use std::{
    collections::BTreeMap,
    fs, io,
    sync::{Arc, Mutex},
};

#[derive(Default)]
struct State {
    operations: BTreeMap<OperationId, Reservation>,
    jobs: BTreeMap<PaneId, Arc<Job>>,
}
struct Keeper {
    instance: Instance,
    state: Mutex<State>,
}
fn result(phase: Phase) -> Result<Outcome, Refusal> {
    match phase {
        Phase::Opened(t) => Ok(Outcome::Opened(t)),
        Phase::Failed => Err(Refusal::LaunchFailed),
        Phase::Reserved | Phase::Dispatched => Err(Refusal::Busy),
        Phase::Cancelled => Err(Refusal::Cancelled),
    }
}
impl Keeper {
    fn open(&self, launch: Launch) -> Result<Outcome, Refusal> {
        launch.validate()?;
        if launch.instance != self.instance {
            return Err(Refusal::Stale);
        }
        let operation = launch.operation;
        let fingerprint = digest(&launch);
        let id = || nonce().map_err(|_| Refusal::Offline);
        let target = Target {
            instance: self.instance,
            pane: PaneId::new(id()?).unwrap(),
            occupant: Revision(1),
            run: RunId::new(id()?).unwrap(),
            attempt: AttemptId::new(id()?).unwrap(),
        };
        {
            let mut state = self.state.lock().unwrap();
            if let Some(op) = state.operations.get(&operation) {
                return result(op.retry(self.instance, fingerprint)?);
            }
            if state.operations.len() >= 1024 || state.jobs.len() >= 128 {
                return Err(Refusal::Exhausted);
            }
            if state.jobs.contains_key(&target.pane) {
                return Err(Refusal::Conflict);
            }
            state
                .operations
                .insert(operation, Reservation::new(self.instance, fingerprint));
        }
        self.state
            .lock()
            .unwrap()
            .operations
            .get_mut(&operation)
            .unwrap()
            .dispatch()?;
        // No global lock spans exec, PTY setup, or terminal communication.
        let job = Job::start(target, launch);
        let mut state = self.state.lock().unwrap();
        let op = state.operations.get_mut(&operation).unwrap();
        op.finish(job.is_ok().then_some(target))?;
        if let Ok(job) = job {
            state.jobs.insert(target.pane, Arc::new(job));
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
        let job = state.jobs.get(&t.pane).ok_or(Refusal::Missing)?;
        if job.target != t {
            return Err(Refusal::Stale);
        }
        Ok(job.clone())
    }
    fn run(&self, mut channel: Channel) -> io::Result<()> {
        channel.accept(Role::Node, self.instance)?;
        let mut attached = None;
        loop {
            let (request, bytes) = channel.next_request()?;
            let response = self
                .handle(&mut attached, request.action, bytes)
                .unwrap_or_else(Outcome::Refused);
            channel.respond(request.call_id, response)?;
        }
    }
    fn handle(
        &self,
        attached: &mut Option<Attachment>,
        action: Action,
        bytes: Vec<u8>,
    ) -> Result<Outcome, Refusal> {
        let view = match action {
            Action::Open(launch) => return self.open(launch),
            Action::Inspect { operation } => {
                return result(
                    self.state
                        .lock()
                        .unwrap()
                        .operations
                        .get(&operation)
                        .ok_or(Refusal::Missing)?
                        .inspect(),
                );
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
            Action::List {} => {
                let jobs: Vec<_> = self.state.lock().unwrap().jobs.values().cloned().collect();
                let mut list = Vec::with_capacity(jobs.len());
                for job in jobs {
                    let Outcome::Status(s) = job.request(
                        Action::Wait {
                            target: job.target,
                            millis: 0,
                        },
                        Vec::new(),
                    )?
                    else {
                        return Err(Refusal::Offline);
                    };
                    list.push(s);
                }
                return Ok(Outcome::Inventory(list));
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
            | Action::Capture { target }
            | Action::Watch { target, .. } => return self.job(target)?.request(action, bytes),
            Action::Detach { view } => {
                if attached.as_ref().is_none_or(|a| a.view != view) {
                    return Err(Refusal::Denied);
                }
                *attached = None;
                return Ok(Outcome::Accepted {});
            }
            Action::Grant { view, .. }
            | Action::Release { view, .. }
            | Action::Resize { view, .. }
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
impl Drop for Attachment {
    fn drop(&mut self) {
        let _ = self
            .job
            .request(Action::Detach { view: self.view }, Vec::new());
    }
}
fn main() -> io::Result<()> {
    let socket = Listener::bind(Service::Keeper)?;
    let boot = fs::read_to_string("/proc/sys/kernel/random/boot_id")?
        .trim()
        .replace('-', "")
        .parse()
        .map_err(io::Error::other)?;
    let keeper = Keeper {
        instance: Instance {
            boot,
            keeper: KeeperId::new(nonce()?).unwrap(),
        },
        state: Mutex::default(),
    };
    println!("gentrix-keeper ready");
    socket.serve(move |channel| keeper.run(channel))
}
