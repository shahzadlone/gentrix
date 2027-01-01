//! A voluntary sleep request belongs to this keeper, not a window, the
//! journal or a shell. Losing either proof drops it without a retry.
mod logind;

use crate::{Keeper, job::Job};
use gentrix_protocol::*;
use std::{
    fs::File,
    os::fd::AsRawFd,
    sync::{Arc, Mutex, Weak},
    thread,
    time::Duration,
};

#[derive(Default)]
pub(super) struct Control {
    // At most one bounded D-Bus call. Never hold the policy, desk or PTY
    // lock across it: the existing grant can expire during that call.
    changing: Mutex<()>,
    policy: Arc<Mutex<Policy>>,
}

#[derive(Default)]
struct Policy {
    revision: Revision,
    reason: PowerReason,
    lease: Option<Lease>,
    watching: bool,
}

struct Lease {
    inhibitor: File,
    leader: Option<Weak<Job>>,
}

impl Lease {
    fn mode(&self) -> Result<PowerMode, PowerReason> {
        let mut fd = libc::pollfd {
            fd: self.inhibitor.as_raw_fd(),
            events: 0,
            revents: 0,
        };
        // SAFETY: one initialized entry and the borrowed write end of
        // logind's FIFO. POLLERR/HUP are reported without requesting I/O.
        if unsafe { libc::poll(&mut fd, 1, 0) } != 0 {
            return Err(PowerReason::InhibitorLost);
        }
        let Some(leader) = &self.leader else {
            return Ok(PowerMode::Continuous);
        };
        let job = leader.upgrade().ok_or(PowerReason::TaskUnavailable)?;
        job.live_pid().ok_or(PowerReason::TaskUnavailable)?;
        Ok(PowerMode::Active(job.target))
    }
}

impl Policy {
    fn current(&mut self) -> PowerState {
        let mode = match self.lease.as_ref().map(Lease::mode) {
            None => PowerMode::Never,
            Some(Ok(mode)) => mode,
            Some(Err(reason)) => {
                self.lease = None;
                // Acquisition reserves room for this automatic release.
                self.revision.0 += 1;
                self.reason = reason;
                PowerMode::Never
            }
        };
        PowerState {
            revision: self.revision,
            mode,
            reason: self.reason,
        }
    }

    fn check(&mut self, expected: Revision) -> Result<PowerMode, Refusal> {
        let current = self.current();
        if current.revision != expected {
            return Err(Refusal::Conflict);
        }
        Ok(current.mode)
    }
}

fn watch(policy: Arc<Mutex<Policy>>) {
    loop {
        thread::sleep(Duration::from_secs(1));
        let mut state = policy.lock().unwrap();
        if state.current().mode == PowerMode::Never {
            state.watching = false;
            return;
        }
    }
}

impl Keeper {
    pub(super) fn power(
        &self,
        instance: Instance,
        change: Option<PowerChange>,
    ) -> Result<Outcome, Refusal> {
        if instance != self.instance {
            return Err(Refusal::Stale);
        }
        let policy = &self.power.policy;
        let Some(change) = change else {
            return Ok(Outcome::Power {
                instance,
                power: policy.lock().unwrap().current(),
            });
        };
        let _change = self.power.changing.try_lock().map_err(|_| Refusal::Busy)?;
        let mut state = policy.lock().unwrap();
        if state.check(change.expected)? != change.mode {
            let next = change.expected.next()?;
            if change.mode == PowerMode::Never {
                state.lease = None;
            } else {
                next.next()?;
                drop(state);
                let leader = if let PowerMode::Active(target) = change.mode {
                    let job = self.job(target)?;
                    job.live_pid().ok_or(Refusal::Stale)?;
                    Some(Arc::downgrade(&job))
                } else {
                    None
                };
                let lease = Lease {
                    inhibitor: logind::acquire(leader.is_some())?,
                    leader,
                };
                state = policy.lock().unwrap();
                state.check(change.expected)?;
                lease.mode().map_err(|reason| match reason {
                    PowerReason::TaskUnavailable => Refusal::Stale,
                    _ => Refusal::Offline,
                })?;
                if !state.watching {
                    let policy = policy.clone();
                    thread::Builder::new()
                        .name("sleep-inhibitor".into())
                        .spawn(move || watch(policy))
                        .map_err(|_| Refusal::Exhausted)?;
                    state.watching = true;
                }
                state.lease = Some(lease);
            }
            state.revision = next;
            state.reason = PowerReason::Selected;
        }
        Ok(Outcome::Power {
            instance,
            power: state.current(),
        })
    }
}
