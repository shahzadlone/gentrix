//! Volatile launches have their own operation namespace and no desk publication.
use super::*;
use std::{env, os::unix::fs::OpenOptionsExt, path::Path};

const MAX_RECEIPTS: usize = 1024;

struct Slot {
    session: Temporary,
    fingerprint: [u8; 32],
    // A pending launch claims its name and pane, but cannot yet be attached.
    job: Option<Arc<Job>>,
}

#[derive(Default)]
pub(super) struct Sessions {
    slots: Vec<Slot>,
    failures: BTreeMap<OperationId, ([u8; 32], Refusal)>,
}

impl Sessions {
    pub fn is_empty(&self) -> bool {
        self.slots.is_empty()
    }

    pub fn panes(&self) -> impl ExactSizeIterator<Item = PaneId> {
        self.slots.iter().map(|s| s.session.target.pane)
    }

    pub fn job(&self, pane: PaneId) -> Option<&Arc<Job>> {
        self.slots
            .iter()
            .find(|s| s.session.target.pane == pane)?
            .job
            .as_ref()
    }

    pub fn launching(&self) -> usize {
        self.slots.iter().filter(|slot| slot.job.is_none()).count()
    }

    pub fn receipts(&self) -> SlotUsage {
        SlotUsage {
            used: self.failures.len() + self.slots.len(),
            limit: MAX_RECEIPTS,
        }
    }

    pub fn inventory(&self) -> Vec<Temporary> {
        self.slots
            .iter()
            .filter(|s| s.job.is_some())
            .map(|s| s.session.clone())
            .collect()
    }

    fn previous(
        &self,
        operation: OperationId,
        fingerprint: [u8; 32],
    ) -> Option<Result<Outcome, Refusal>> {
        if let Some(&(prior, error)) = self.failures.get(&operation) {
            return Some(Err(if prior == fingerprint {
                error
            } else {
                Refusal::Conflict
            }));
        }
        let slot = self
            .slots
            .iter()
            .find(|s| s.session.operation == operation)?;
        Some(if slot.fingerprint != fingerprint {
            Err(Refusal::Conflict)
        } else if slot.job.is_none() {
            Err(Refusal::Busy)
        } else {
            Ok(Outcome::Opened(slot.session.target))
        })
    }
}

impl Keeper {
    pub fn open_temporary(&self, action: Action) -> Result<Outcome, Refusal> {
        let fingerprint = digest(&action);
        let Action::TemporaryOpen {
            operation,
            instance,
            name,
            ..
        } = action
        else {
            unreachable!()
        };
        if instance != self.instance {
            return Err(Refusal::Stale);
        }
        let fresh = self.fresh_job();
        let (task, target) = {
            let mut state = self.state.lock().unwrap();
            let sessions = &state.temporary;
            if let Some(result) = sessions.previous(operation, fingerprint) {
                return result;
            }
            // Bound even failed operations without evicting a retry decision.
            if sessions.receipts().used >= MAX_RECEIPTS {
                return Err(Refusal::Exhausted);
            }
            let admitted = (|| {
                validate_purpose(&name)?;
                if sessions.slots.iter().any(|s| s.session.name == name) {
                    return Err(Refusal::Conflict);
                }
                if sessions.slots.len() >= MAX_TEMPORARIES {
                    return Err(Refusal::Exhausted);
                }
                let (task, target) = fresh?;
                state.check_pane(target.pane)?;
                Ok((task, target))
            })();
            let (task, target) = admitted.inspect_err(|&error| {
                state
                    .temporary
                    .failures
                    .insert(operation, (fingerprint, error));
            })?;
            state.temporary.slots.push(Slot {
                session: Temporary {
                    operation,
                    name,
                    target,
                },
                fingerprint,
                job: None,
            });
            (task, target)
        };

        // Pin the keeper's HOME through exec, never accepting a client path.
        let started = (|| {
            let home = env::var_os("HOME").ok_or(Refusal::Invalid)?;
            if !Path::new(&home).is_absolute() {
                return Err(Refusal::Invalid);
            }
            let dir = fs::OpenOptions::new()
                .read(true)
                .custom_flags(libc::O_PATH | libc::O_DIRECTORY)
                .open(home)
                .map_err(|_| Refusal::Invalid)?;
            let launch = Launch {
                operation,
                instance,
                program: "/bin/sh".into(),
                args: Vec::new(),
                cwd: gentrix_local::project::descriptor(&dir),
                size: Size::DEFAULT,
                cell_pixels: None,
                purpose: None,
            };
            Job::start(target, task, launch, None, None).map_err(|_| Refusal::LaunchFailed)
        })();
        let mut state = self.state.lock().unwrap();
        let sessions = &mut state.temporary;
        let index = sessions
            .slots
            .iter()
            .position(|s| s.session.operation == operation)
            .unwrap();
        match started {
            Ok((job, start)) => {
                sessions.slots[index].job = Some(Arc::new(job));
                let _ = start.send(());
                Ok(Outcome::Opened(target))
            }
            Err(error) => {
                sessions.slots.remove(index);
                sessions.failures.insert(operation, (fingerprint, error));
                Err(error)
            }
        }
    }
}
