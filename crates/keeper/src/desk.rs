use super::*;
use gentrix_core::layout::{
    MAX_PANES, arrange, check_split, create_space, edit, has_space, move_tab,
};
use std::{collections::BTreeSet, sync::RwLock};

pub type Gate = Arc<RwLock<bool>>;

pub fn clock() -> Result<Revision, Refusal> {
    let mut time = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    // SAFETY: clock_gettime writes a single initialized timespec. BOOTTIME
    // counts suspend and is comparable only inside the same boot identity.
    if unsafe { libc::clock_gettime(libc::CLOCK_BOOTTIME, &mut time) } != 0 {
        return Err(Refusal::Offline);
    }
    Ok(Revision(
        time.tv_sec as u64 * 1000 + time.tv_nsec as u64 / 1_000_000,
    ))
}

#[derive(Clone)]
enum Decision {
    Tab(Changed),
    Space(CreatedSpace),
}
impl Decision {
    fn outcome(self) -> Outcome {
        match self {
            Self::Tab(changed) => Outcome::Changed(changed),
            Self::Space(created) => Outcome::CreatedSpace(created),
        }
    }
}

pub struct State {
    pub operations: BTreeMap<OperationId, Reservation>,
    pub jobs: BTreeMap<PaneId, Arc<Job>>,
    pub temporary: temporary::Sessions,
    pub layout: Layout,
    // A reserved tab cannot change membership, park or recover until the
    // pending preflight or allocation finishes. No mutex spans spawn or I/O.
    pending: BTreeSet<TabId>,
    launching: BTreeMap<TabId, PaneId>,
    decisions: BTreeMap<OperationId, ([u8; 32], Result<Decision, Refusal>)>,
    editing: BTreeMap<OperationId, [u8; 32]>,
}
impl State {
    pub fn new(instance: Instance, space: SpaceId) -> Self {
        Self {
            operations: BTreeMap::new(),
            jobs: BTreeMap::new(),
            temporary: temporary::Sessions::default(),
            layout: Layout {
                instance,
                space,
                spaces: Vec::new(),
                revision: Revision(0),
                tabs: Vec::new(),
                tasks: Vec::new(),
            },
            pending: BTreeSet::new(),
            launching: BTreeMap::new(),
            decisions: BTreeMap::new(),
            editing: BTreeMap::new(),
        }
    }
    pub fn witness(&self) -> Vec<(OperationId, [u8; 32])> {
        self.operations
            .iter()
            .map(|(&op, reservation)| (op, reservation.fingerprint()))
            .chain(
                self.decisions
                    .iter()
                    .map(|(&op, &(digest, _))| (op, digest)),
            )
            .chain(self.editing.iter().map(|(&op, &digest)| (op, digest)))
            .collect()
    }
    pub fn previous(
        &self,
        op: OperationId,
        fingerprint: Option<[u8; 32]>,
    ) -> Option<Result<Outcome, Refusal>> {
        if let Some((prior, receipt)) = self.decisions.get(&op) {
            if fingerprint.is_some_and(|f| f != *prior) {
                return Some(Err(Refusal::Conflict));
            }
            return Some(receipt.clone().map(Decision::outcome));
        }
        if self.editing.contains_key(&op) {
            return Some(Err(Refusal::Busy));
        }
        self.operations.get(&op).map(|r| match fingerprint {
            Some(f) => result(r.retry(self.layout.instance, f)?),
            None => result(r.inspect()),
        })
    }
    pub fn resolve(&self, selector: Selector) -> Result<Location, Refusal> {
        let job = match selector {
            Selector::Pane(id) => self.jobs.get(&id).ok_or(Refusal::Missing)?,
            Selector::Task(id) => self
                .jobs
                .values()
                .find(|j| j.task == id)
                .ok_or(Refusal::Missing)?,
            Selector::Purpose(label) => {
                validate_purpose(&label)?;
                let mut matches = self
                    .jobs
                    .values()
                    .filter(|j| j.purpose.as_ref() == Some(&label));
                let job = matches.next().ok_or(Refusal::Missing)?;
                if matches.next().is_some() {
                    return Err(Refusal::Ambiguous);
                }
                job
            }
        };
        let tab = self
            .layout
            .tabs
            .iter()
            .find(|t| t.targets().any(|target| target == job.target))
            .ok_or(Refusal::Stale)?;
        Ok(Location {
            task: job.task,
            project: self
                .layout
                .tasks
                .iter()
                .find(|b| b.run == job.target.run)
                .and_then(|b| b.project),
            purpose: job.purpose.clone(),
            space: tab.space.unwrap_or(self.layout.space),
            tab: tab.id,
            tab_revision: tab.revision,
            target: job.target,
            parked: tab.hold.is_some(),
            ended: tab.end.is_some(),
        })
    }

    pub fn check_allocation(
        &self,
        layout: Revision,
        origin: ShellOrigin,
        space: SpaceId,
        placement: Option<Placement>,
    ) -> Result<(), Refusal> {
        if layout != self.layout.revision || !has_space(&self.layout, space) {
            return Err(Refusal::Stale);
        }
        if origin == ShellOrigin::Initial
            && (space != self.layout.space
                || !self.operations.is_empty()
                || !self.layout.spaces.is_empty()
                || !self.temporary.is_empty())
        {
            return Err(Refusal::Conflict);
        }
        if let Some(p) = placement {
            let tab = self.tab(p.tab)?;
            if tab.space.unwrap_or(self.layout.space) != space {
                return Err(Refusal::Stale);
            }
            check_split(tab, p)?;
            if self.pending.contains(&p.tab) {
                return Err(Refusal::Conflict);
            }
        }
        Ok(())
    }

    fn capacity(&self) -> Result<(), Refusal> {
        if self.operations.len() + self.decisions.len() + self.editing.len() >= 1024 {
            return Err(Refusal::Exhausted);
        }
        Ok(())
    }
    fn tab(&self, id: TabId) -> Result<&Tab, Refusal> {
        self.layout
            .tabs
            .iter()
            .find(|t| t.id == id)
            .ok_or(Refusal::Missing)
    }
    // Both kinds of launch claim a pane under the same desk lock, before exec.
    pub fn check_pane(&self, pane: PaneId) -> Result<(), Refusal> {
        if self.jobs.len() + self.launching.len() + self.temporary.panes().len() >= MAX_PANES {
            return Err(Refusal::Exhausted);
        }
        if self.jobs.contains_key(&pane)
            || self.launching.values().any(|&p| p == pane)
            || self.temporary.panes().any(|p| p == pane)
        {
            return Err(Refusal::Conflict);
        }
        Ok(())
    }
    pub fn reserve(
        &mut self,
        operation: OperationId,
        fingerprint: [u8; 32],
        (id, pane): (TabId, PaneId),
        placement: Option<Placement>,
        destination: Option<SpaceId>,
        project: Option<ProjectId>,
    ) -> Result<(Gate, Option<SpaceId>), Refusal> {
        self.capacity()?;
        let gate = (|| {
            self.check_pane(pane)?;
            let binding = if let Some(p) = placement {
                let tab = self.tab(id)?;
                check_split(tab, p)?;
                if !self
                    .layout
                    .tasks
                    .iter()
                    .any(|b| b.run == p.anchor.run && b.project == project)
                {
                    return Err(Refusal::Stale);
                }
                (self.jobs[&p.anchor.pane].parked.clone(), tab.space)
            } else {
                if self.tab(id).is_ok() {
                    return Err(Refusal::Conflict);
                }
                if destination.is_some_and(|space| !has_space(&self.layout, space)) {
                    return Err(Refusal::Stale);
                }
                (
                    Gate::default(),
                    destination.filter(|id| *id != self.layout.space),
                )
            };
            if !self.pending.insert(id) {
                return Err(Refusal::Conflict);
            }
            Ok(binding)
        })();
        if let Err(e) = gate {
            self.decisions.insert(operation, (fingerprint, Err(e)));
            return Err(e);
        }
        self.launching.insert(id, pane);
        self.operations.insert(
            operation,
            Reservation::new(self.layout.instance, fingerprint),
        );
        gate
    }
    fn rearrange(&mut self, request: Edit, arrangement: Arrangement) -> Result<Changed, Refusal> {
        if self.pending.contains(&request.tab) {
            return Err(Refusal::Conflict);
        }
        let revision = self.layout.revision.next()?;
        let tab = self
            .layout
            .tabs
            .iter_mut()
            .find(|t| t.id == request.tab)
            .ok_or(Refusal::Stale)?;
        arrange(tab, request.expected, arrangement)?;
        self.layout.revision = revision;
        Ok(Changed {
            instance: request.instance,
            tab: tab.id,
            revision: tab.revision,
            hold: None,
            destination: None,
            stops: Vec::new(),
        })
    }

    pub fn release(&mut self, id: TabId) {
        self.pending.remove(&id);
        self.launching.remove(&id);
    }
    pub fn place(
        &mut self,
        id: TabId,
        placement: Option<Placement>,
        space: Option<SpaceId>,
        project: Option<ProjectId>,
        job: Job,
    ) {
        let target = job.target;
        if let Some(p) = placement {
            let tab = self.layout.tabs.iter_mut().find(|t| t.id == id).unwrap();
            tab.splits.push(Branch {
                anchor: p.anchor.pane,
                side: p.side,
                target,
                fork: tab
                    .splits
                    .first()
                    .and_then(|b| b.fork)
                    .map(|_| Revision(tab.revision.0 + 1)),
            });
            tab.revision.0 += 1;
        } else {
            self.layout.tabs.push(Tab {
                id,
                space,
                root: target,
                revision: Revision(1),
                splits: Vec::new(),
                hold: None,
                end: None,
            });
        }
        self.layout.tasks.push(Binding {
            task: job.task,
            run: target.run,
            project,
        });
        self.jobs.insert(target.pane, Arc::new(job));
        self.layout.revision.0 += 1;
    }
}
impl Keeper {
    pub fn create(&self, action: Action) -> Result<Outcome, Refusal> {
        let fingerprint = digest(&action);
        let Action::CreateSpace {
            operation,
            instance,
            name,
        } = action
        else {
            unreachable!()
        };
        if instance != self.instance {
            return Err(Refusal::Stale);
        }
        let id = SpaceId::new(nonce().map_err(|_| Refusal::Offline)?).unwrap();
        let mut state = self.state.lock().unwrap();
        if let Some(prior) = state.previous(operation, Some(fingerprint)) {
            return prior;
        }
        state.capacity()?;
        let result = create_space(&mut state.layout, Space { id, name });
        if result.is_ok() {
            self.feed.created(operation, id);
        }
        state
            .decisions
            .insert(operation, (fingerprint, result.map(Decision::Space)));
        result.map(Outcome::CreatedSpace)
    }

    pub fn review_end(
        &self,
        id: TabId,
        expected: Revision,
        hold: OperationId,
        slot: &mut Option<end::Review>,
    ) -> Result<Outcome, Refusal> {
        let jobs: Vec<_> = {
            let s = self.state.lock().unwrap();
            let tab = s.tab(id)?;
            if tab.revision != expected
                || tab.hold.map(|h| h.operation) != Some(hold)
                || s.pending.contains(&id)
            {
                return Err(Refusal::Stale);
            }
            tab.targets().map(|t| s.jobs[&t.pane].clone()).collect()
        };
        let (review, outcome) = end::Review::issue(id, expected, hold, &jobs)?;
        *slot = Some(review);
        Ok(outcome)
    }
    pub fn change(&self, request: Edit, review: Option<end::Review>) -> Result<Outcome, Refusal> {
        if request.instance != self.instance {
            return Err(Refusal::Stale);
        }
        let op = request.operation;
        let fingerprint = digest(&Action::Edit(request));
        let jobs: Vec<_> = {
            let mut s = self.state.lock().unwrap();
            if let Some(result) = s.previous(op, Some(fingerprint)) {
                return result;
            }
            s.capacity()?;
            if let Change::Arrange(arrangement) = request.change {
                // No jobs, writer gates, input queues or size leases participate.
                let result = s.rearrange(request, arrangement);
                if let Ok(changed) = &result {
                    self.feed.publish(
                        request.tab,
                        Activity::Rearranged {
                            operation: op,
                            revision: changed.revision,
                        },
                    );
                }
                s.decisions
                    .insert(op, (fingerprint, result.clone().map(Decision::Tab)));
                return result.map(Outcome::Changed);
            }
            if let Change::Move {
                source,
                destination,
                ..
            } = request.change
            {
                // No job or grant changes. Commit membership and publish the
                // event under the same desk lock as open and park.
                let result = if s.pending.contains(&request.tab) {
                    Err(Refusal::Conflict)
                } else {
                    move_tab(&mut s.layout, request)
                };
                if let Ok(changed) = &result {
                    self.feed.publish(
                        request.tab,
                        Activity::Moved {
                            operation: op,
                            revision: changed.revision,
                            source,
                            destination,
                        },
                    );
                }
                s.decisions
                    .insert(op, (fingerprint, result.clone().map(Decision::Tab)));
                return result.map(Outcome::Changed);
            }
            if let Change::End { hold, .. } = request.change {
                let tab = s.tab(request.tab)?;
                if tab.revision != request.expected || tab.hold.map(|h| h.operation) != Some(hold) {
                    s.decisions.insert(op, (fingerprint, Err(Refusal::Stale)));
                    return Err(Refusal::Stale);
                }
                tab.revision.next()?;
            }
            if s.tab(request.tab).is_err() || !s.pending.insert(request.tab) {
                s.decisions
                    .insert(op, (fingerprint, Err(Refusal::Conflict)));
                return Err(Refusal::Conflict);
            }
            s.editing.insert(op, fingerprint);
            s.tab(request.tab)?
                .targets()
                .map(|t| s.jobs[&t.pane].clone())
                .collect()
        };
        // Hold the gate through the membership commit. Every grant, resize and
        // write also passes it. Readers and the parser are never suspended.
        let mut gate = jobs[0].parked.write().unwrap();
        let preflight = if matches!(request.change, Change::Park { .. }) {
            jobs.iter().try_for_each(|job| {
                let s = job.status()?;
                if s.grants.writer.owner.is_some() || s.grants.size.owner.is_some() {
                    return Err(Refusal::Conflict);
                }
                if !matches!(
                    job.request(Action::PasteStatus { target: s.target }, Vec::new())?,
                    Outcome::PasteState {
                        pending: false,
                        interrupted: None
                    }
                ) {
                    return Err(Refusal::Conflict);
                }
                Ok(())
            })
        } else {
            Ok(())
        };
        let prepared = preflight.and_then(|()| {
            let now = clock()?;
            let stops = if matches!(request.change, Change::End { .. }) {
                review.ok_or(Refusal::Denied)?.apply(request, now, &jobs)?
            } else {
                Vec::new()
            };
            Ok((now, stops))
        });
        let mut s = self.state.lock().unwrap();
        let receipt = prepared.and_then(|(now, stops)| {
            let tab = s
                .layout
                .tabs
                .iter_mut()
                .find(|t| t.id == request.tab)
                .unwrap();
            let mut changed = if stops
                .iter()
                .any(|s| matches!(s.state, StopState::Blocked | StopState::Unknown))
            {
                // Preserve a recovery path for survivors. A partial signal is
                // neither a committed tab end nor permission to repeat it.
                tab.revision = tab.revision.next()?;
                Changed {
                    instance: self.instance,
                    tab: tab.id,
                    revision: tab.revision,
                    hold: tab.hold,
                    destination: None,
                    stops: Vec::new(),
                }
            } else {
                edit(tab, request, now)?
            };
            changed.stops = stops;
            *gate = changed.hold.is_some() || tab.end.is_some();
            self.feed.publish(
                tab.id,
                Activity::Changed {
                    operation: op,
                    revision: changed.revision,
                    hold: changed.hold,
                    ended: tab.end.is_some(),
                },
            );
            s.layout.revision.0 += 1;
            Ok(changed)
        });
        s.pending.remove(&request.tab);
        s.editing.remove(&op);
        s.decisions
            .insert(op, (fingerprint, receipt.clone().map(Decision::Tab)));
        receipt.map(Outcome::Changed)
    }
}
