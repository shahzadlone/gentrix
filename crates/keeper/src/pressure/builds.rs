use super::*;
use gentrix_local::memory::BuildGroup;

// Bound pinned descriptors and the worst-case memory report (each entry
// has at most 25 levels). Never drop a live scope to admit a new one.
const MAX_BUILDS: usize = 32;

pub(super) struct Tracked {
    origin: BuildOrigin,
    group: BuildGroup,
}

impl Keeper {
    pub(crate) fn admit_build(&self, request: BuildAdmission) -> Result<Outcome, Refusal> {
        let BuildAdmission {
            target,
            pid,
            expected,
            origin,
        } = request;
        if origin.run != target.run || pid == 0 || pid > i32::MAX as u32 {
            return Err(Refusal::Invalid);
        }
        let job = self.job(target)?;
        let leader = job.live_pid().ok_or(Refusal::Exited)?;
        // The node checked this exact installed peer PID. The initiating
        // task must still own the terminal session, not just a matching ID.
        // SAFETY: getsid queries a positive process ID and takes no pointers.
        if leader == pid || unsafe { libc::getsid(pid as i32) } != leader as i32 {
            return Err(Refusal::Denied);
        }
        let group = BuildGroup::pin(pid, origin).ok_or(Refusal::Stale)?;
        if self.pressure.0.lock().unwrap().active.len() == MAX_BUILDS {
            self.pressure.retire_empty();
        }
        let tracked = Arc::new(Tracked { origin, group });
        // No filesystem reads while holding the desk or publication lock.
        let desk = self.state.lock().unwrap();
        let location = desk.resolve(Selector::Pane(target.pane))?;
        if location.target != target
            || location.ended
            || location.parked
            || location.closed.is_some()
            || job.live_pid() != Some(leader)
        {
            return Err(Refusal::Stale);
        }
        let mut state = self.pressure.0.lock().unwrap();
        if state.builds.deferred
            || state.builds.revision != expected
            || state.active.contains_key(&origin.build)
        {
            return Err(Refusal::Conflict);
        }
        if state.active.len() == MAX_BUILDS {
            return Err(Refusal::Exhausted);
        }
        state.active.insert(origin.build, tracked);
        Ok(Outcome::BuildAdmitted {
            build: origin.build,
        })
    }
}

impl Monitor {
    fn visit_builds(&self, run: Option<RunId>, mut visit: impl FnMut(&Tracked, bool)) {
        let snapshot: Vec<_> = self
            .0
            .lock()
            .unwrap()
            .active
            .values()
            .filter(|entry| run.is_none_or(|id| id == entry.origin.run))
            .cloned()
            .collect();
        let mut buf = String::new();
        for entry in snapshot {
            match entry.group.populated(&mut buf) {
                Some(false) => {
                    let mut state = self.0.lock().unwrap();
                    let id = entry.origin.build;
                    if state
                        .active
                        .get(&id)
                        .is_some_and(|current| Arc::ptr_eq(current, &entry))
                    {
                        state.active.remove(&id);
                    }
                }
                populated => visit(&entry, populated.is_some()),
            }
        }
    }

    pub(super) fn retire_empty(&self) {
        self.visit_builds(None, |_, _| {});
    }

    pub(crate) fn build_levels(
        &self,
        run: Option<RunId>,
        scan: &mut Scan,
    ) -> Vec<(BuildOrigin, Option<Levels>)> {
        let mut builds = Vec::new();
        self.visit_builds(run, |entry, known| {
            let levels = if known {
                scan.build_levels(&entry.group)
            } else {
                None
            };
            builds.push((entry.origin, levels));
        });
        builds
    }
}
