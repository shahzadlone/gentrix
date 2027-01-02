use super::*;
use gentrix_core::layout::{
    ArrangementHistory, MAX_OPERATIONS, MAX_PANES, check_park_tabs, check_split, close_pane,
    create_space, edit, has_space, move_tab, move_tabs, park_tabs, rename_space, tab_id_in_use,
};
use std::{collections::BTreeSet, sync::RwLockWriteGuard};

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
    Moved(MovedTabs),
    Transferred(Box<TransferredPane>),
    Promoted(Box<PromotedScratch>),
    Parked(ParkedTabs),
    Space(CreatedSpace),
    Rename(RenamedSpace),
}
impl Decision {
    fn outcome(self) -> Outcome {
        match self {
            Self::Tab(changed) => Outcome::Changed(changed),
            Self::Moved(moved) => Outcome::MovedTabs(moved),
            Self::Transferred(receipt) => Outcome::TransferredPane(receipt),
            Self::Promoted(receipt) => Outcome::PromotedScratch(receipt),
            Self::Parked(parked) => Outcome::ParkedTabs(parked),
            Self::Space(created) => Outcome::CreatedSpace(created),
            Self::Rename(renamed) => Outcome::RenamedSpace(renamed),
        }
    }
}

struct ParkJobs {
    tabs: Vec<TabId>,
    jobs: Vec<Arc<Job>>,
}

// Only reserved, disjoint tab sets may acquire multiple job gates. Never
// hold the desk lock while waiting for a grant, resize or input to finish.
fn fence(jobs: &[Arc<Job>]) -> Vec<RwLockWriteGuard<'_, bool>> {
    jobs.iter().map(|job| job.parked.write().unwrap()).collect()
}

pub struct State {
    pub operations: BTreeMap<OperationId, Reservation>,
    pub jobs: BTreeMap<PaneId, Arc<Job>>,
    pub temporary: temporary::Sessions,
    pub layout: Layout,
    arrangements: BTreeMap<TabId, ArrangementHistory>,
    // A reserved tab cannot change membership, park or recover until the
    // pending preflight or allocation finishes. No mutex spans spawn or I/O.
    pub(super) pending: BTreeSet<TabId>,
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
            arrangements: BTreeMap::new(),
            layout: Layout {
                instance,
                space,
                spaces: Vec::new(),
                renames: None,
                revision: Revision(0),
                tabs: Vec::new(),
                retired: None,
                closed: Vec::new(),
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
        let (space, tab, tab_revision, parked, ended, closed) =
            if let Some(c) = self.layout.closed.iter().find(|c| c.target == job.target) {
                (c.space, c.tab, c.revision, false, false, Some(c.operation))
            } else {
                let tab = self
                    .layout
                    .tabs
                    .iter()
                    .find(|t| t.targets().any(|target| target == job.target))
                    .ok_or(Refusal::Stale)?;
                (
                    tab.space.unwrap_or(self.layout.space),
                    tab.id,
                    tab.revision,
                    tab.hold.is_some(),
                    tab.end.is_some(),
                    None,
                )
            };
        Ok(Location {
            task: job.task,
            project: self
                .layout
                .tasks
                .iter()
                .find(|b| b.run == job.target.run)
                .and_then(|b| b.project),
            purpose: job.purpose.clone(),
            space,
            tab,
            tab_revision,
            target: job.target,
            parked,
            ended,
            closed,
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
        // New tabs have no common anchor to lock. A competing review must
        // not consume the same layout revision while exec is unlocked and
        // the first launch hasn't published its tab yet.
        if placement.is_none() && !self.launching.is_empty() {
            return Err(Refusal::Conflict);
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

    fn charged_operations(&self) -> usize {
        self.operations.len() + self.decisions.len() + self.editing.len()
    }
    fn charged_panes(&self) -> usize {
        self.jobs.len() + self.launching.len() + self.temporary.panes().len()
    }
    pub(super) fn usage(&self) -> KeeperCapacity {
        KeeperCapacity {
            instance: self.layout.instance,
            revision: self.layout.revision,
            spaces: SlotUsage {
                used: 1 + self.layout.spaces.len(),
                limit: gentrix_core::layout::MAX_SPACES,
            },
            tabs: self.layout.tabs.len(),
            tasks: self.jobs.len(),
            removed: self.layout.closed.len(),
            launching: self.launching.len(),
            panes: SlotUsage {
                used: self.charged_panes(),
                limit: MAX_PANES,
            },
            temporary: SlotUsage {
                used: self.temporary.panes().len(),
                limit: MAX_TEMPORARIES,
            },
            temporary_launching: self.temporary.launching(),
            operations: SlotUsage {
                used: self.charged_operations(),
                limit: MAX_OPERATIONS,
            },
            temporary_operations: self.temporary.receipts(),
        }
    }
    fn capacity(&self) -> Result<(), Refusal> {
        if self.charged_operations() >= MAX_OPERATIONS {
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
        if self.charged_panes() >= MAX_PANES {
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
    pub(super) fn check_binding(
        &self,
        anchor: Target,
        project: Option<ProjectId>,
    ) -> Result<(), Refusal> {
        if !self
            .layout
            .tasks
            .iter()
            .any(|b| b.run == anchor.run && b.project == project)
        {
            return Err(Refusal::Stale);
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
    ) -> Result<Option<SpaceId>, Refusal> {
        self.capacity()?;
        let space = (|| {
            self.check_pane(pane)?;
            let binding = if let Some(p) = placement {
                let tab = self.tab(id)?;
                check_split(tab, p)?;
                self.check_binding(p.anchor, project)?;
                tab.space
            } else {
                if tab_id_in_use(&self.layout, id) {
                    return Err(Refusal::Conflict);
                }
                if destination.is_some_and(|space| !has_space(&self.layout, space)) {
                    return Err(Refusal::Stale);
                }
                destination.filter(|id| *id != self.layout.space)
            };
            if !self.pending.insert(id) {
                return Err(Refusal::Conflict);
            }
            Ok(binding)
        })();
        if let Err(e) = space {
            self.decisions.insert(operation, (fingerprint, Err(e)));
            return Err(e);
        }
        self.launching.insert(id, pane);
        self.operations.insert(
            operation,
            Reservation::new(self.layout.instance, fingerprint),
        );
        space
    }
    fn reserve_park(
        &mut self,
        request: &ParkTabs,
        fingerprint: [u8; 32],
    ) -> Result<ParkJobs, Refusal> {
        let tabs = check_park_tabs(&self.layout, request)?;
        if request.tabs.iter().any(|t| self.pending.contains(&t.tab)) {
            return Err(Refusal::Conflict);
        }
        let mut ids = Vec::with_capacity(request.tabs.len());
        let mut jobs = Vec::with_capacity(request.tabs.len());
        for tab in tabs {
            ids.push(tab.id);
            jobs.extend(tab.targets().map(|target| self.jobs[&target.pane].clone()));
        }
        self.pending.extend(ids.iter().copied());
        self.editing.insert(request.operation, fingerprint);
        Ok(ParkJobs { tabs: ids, jobs })
    }

    pub(super) fn review_arrangement(
        &self,
        id: TabId,
        expected: Revision,
        direction: ArrangementDirection,
    ) -> Result<Outcome, Refusal> {
        if self.pending.contains(&id) {
            return Err(Refusal::Conflict);
        }
        let tab = self.tab(id)?;
        let empty = ArrangementHistory::default();
        let history = self.arrangements.get(&id).unwrap_or(&empty);
        let review = history.review(tab, expected, direction)?;
        Ok(Outcome::ArrangementReview(Box::new(review)))
    }

    // Splits and transfers preserve a common binding. Never silently include a
    // sibling that started somewhere else, even if its current cwd now matches.
    fn promote(
        &mut self,
        request: &ScratchPromotion,
        project: &Project,
        check: bool,
    ) -> Result<Revision, Refusal> {
        if self.pending.contains(&request.tab) {
            return Err(Refusal::Conflict);
        }
        let layout = &mut self.layout;
        let tab = layout
            .tabs
            .iter_mut()
            .find(|t| t.id == request.tab)
            .ok_or(Refusal::Stale)?;
        if tab.revision != request.expected
            || tab.space.unwrap_or(layout.space) != request.space
            || tab.hold.is_some()
            || tab.end.is_some()
            || !tab.targets().any(|target| target == request.target)
        {
            return Err(Refusal::Stale);
        }
        let mut runs = BTreeSet::new();
        for target in tab.targets() {
            let job = &self.jobs[&target.pane];
            if job.directory != Some(project.identity) || job.starting != project.root {
                return Err(Refusal::Conflict);
            }
            runs.insert(target.run);
        }
        if layout
            .tasks
            .iter()
            .any(|b| runs.contains(&b.run) && b.project.is_some())
        {
            return Err(Refusal::Stale);
        }
        let revision = tab.revision.next()?;
        let next = layout.revision.next()?;
        if !check {
            for binding in &mut layout.tasks {
                if runs.contains(&binding.run) {
                    binding.project = Some(project.id);
                }
            }
            tab.revision = revision;
            layout.revision = next;
        }
        Ok(revision)
    }

    fn rearrange(&mut self, request: Edit) -> Result<Changed, Refusal> {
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
        self.arrangements
            .entry(tab.id)
            .or_default()
            .apply(tab, request)?;
        self.layout.revision = revision;
        Ok(Changed {
            instance: request.instance,
            tab: tab.id,
            revision: tab.revision,
            hold: None,
            destination: None,
            closed: None,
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
            // Moving or closing a pane can remove the last fork. Never recycle its ordinal
            // when a later launch splits that single pane again.
            let explicit = tab.splits.first().map_or(
                self.layout.retired.is_some() || !self.layout.closed.is_empty(),
                |b| b.fork.is_some(),
            );
            tab.splits.push(Branch {
                anchor: p.anchor.pane,
                side: p.side,
                target,
                fork: explicit.then_some(Revision(tab.revision.0 + 1)),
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

    pub fn rename(&self, action: Action) -> Result<Outcome, Refusal> {
        let fingerprint = digest(&action);
        let Action::RenameSpace {
            operation,
            instance,
            space,
            expected,
            name,
        } = action
        else {
            unreachable!()
        };
        if instance != self.instance {
            return Err(Refusal::Stale);
        }
        let mut state = self.state.lock().unwrap();
        if let Some(prior) = state.previous(operation, Some(fingerprint)) {
            return prior;
        }
        state.capacity()?;
        let result = rename_space(&mut state.layout, operation, space, expected, name);
        if let Ok(receipt) = result {
            self.feed.renamed(receipt);
        }
        state
            .decisions
            .insert(operation, (fingerprint, result.map(Decision::Rename)));
        result.map(Outcome::RenamedSpace)
    }

    pub fn move_group(&self, action: Action) -> Result<Outcome, Refusal> {
        let fingerprint = digest(&action);
        let Action::MoveTabs(request) = action else {
            unreachable!()
        };
        if request.instance != self.instance {
            return Err(Refusal::Stale);
        }
        let op = request.operation;
        let mut state = self.state.lock().unwrap();
        if let Some(prior) = state.previous(op, Some(fingerprint)) {
            return prior;
        }
        state.capacity()?;
        let result = if request.tabs.iter().any(|t| state.pending.contains(&t.tab)) {
            Err(Refusal::Conflict)
        } else {
            move_tabs(&mut state.layout, request)
        };
        if let Ok(moved) = &result {
            self.feed
                .moved(op, moved.source, moved.destination, &moved.tabs);
        }
        state
            .decisions
            .insert(op, (fingerprint, result.clone().map(Decision::Moved)));
        result.map(Outcome::MovedTabs)
    }

    pub fn promote(&self, action: Action) -> Result<Outcome, Refusal> {
        let Action::PromoteScratch { ref request, check } = action else {
            unreachable!()
        };
        let op = request.operation;
        let fingerprint = (!check).then(|| digest(&action));
        // Compare the node's catalog fingerprint with the keeper's immutable
        // launch evidence. No filesystem lookup while holding the desk lock.
        let pinned = (|| {
            let job = self.job(request.target).map_err(|_| Refusal::Stale)?;
            if job.task != request.task || job.scratch != Some(request.origin) {
                return Err(Refusal::Stale);
            }
            let project = Project {
                id: request.project,
                root: job.starting.clone(),
                identity: job.directory.ok_or(Refusal::Stale)?,
            };
            if gentrix_local::project::fingerprint(&project) != request.pin {
                return Err(Refusal::Stale);
            }
            let handle = gentrix_local::project::pin(&project).map_err(|_| Refusal::Stale)?;
            Ok((project, handle))
        })();
        let mut state = self.state.lock().unwrap();
        if let Some(previous) = state.previous(op, fingerprint) {
            return if check {
                Err(Refusal::Conflict)
            } else {
                previous
            };
        }
        state.capacity()?;
        let result = pinned
            .as_ref()
            .map_err(|e| *e)
            .and_then(|(project, _)| state.promote(request, project, check));
        let Some(fingerprint) = fingerprint else {
            result?;
            return Ok(Outcome::Unreserved {
                operation: op,
                instance: self.instance,
            });
        };
        let receipt = result.map(|revision| {
            self.feed.publish(
                request.tab,
                Activity::Promoted {
                    operation: op,
                    revision,
                },
            );
            Box::new(PromotedScratch {
                request: **request,
                revision,
            })
        });
        state
            .decisions
            .insert(op, (fingerprint, receipt.clone().map(Decision::Promoted)));
        receipt.map(Outcome::PromotedScratch)
    }

    pub fn transfer(&self, request: TransferPane) -> Result<Outcome, Refusal> {
        if request.instance != self.instance {
            return Err(Refusal::Stale);
        }
        let op = request.operation;
        let fingerprint = digest(&Action::TransferPane(request));
        let mut state = self.state.lock().unwrap();
        if let Some(prior) = state.previous(op, Some(fingerprint)) {
            return prior;
        }
        state.capacity()?;
        let result = if state.pending.contains(&request.source.tab)
            || state.pending.contains(&request.destination.id())
        {
            Err(Refusal::Conflict)
        } else {
            self.feed.transfer(&mut state.layout, request).map(Box::new)
        };
        if result.is_ok() {
            state.arrangements.remove(&request.source.tab);
            state.arrangements.remove(&request.destination.id());
        }
        state
            .decisions
            .insert(op, (fingerprint, result.clone().map(Decision::Transferred)));
        result.map(Outcome::TransferredPane)
    }

    pub fn park_group(&self, action: Action) -> Result<Outcome, Refusal> {
        let fingerprint = digest(&action);
        let Action::ParkTabs(request) = action else {
            unreachable!()
        };
        if request.instance != self.instance {
            return Err(Refusal::Stale);
        }
        let op = request.operation;
        let reserved = {
            let mut state = self.state.lock().unwrap();
            if let Some(prior) = state.previous(op, Some(fingerprint)) {
                return prior;
            }
            state.capacity()?;
            match state.reserve_park(&request, fingerprint) {
                Ok(reserved) => reserved,
                Err(reason) => {
                    state.decisions.insert(op, (fingerprint, Err(reason)));
                    return Err(reason);
                }
            }
        };
        self.park_reserved(request, reserved)
    }

    fn park_reserved(&self, request: ParkTabs, reserved: ParkJobs) -> Result<Outcome, Refusal> {
        let mut gates = fence(&reserved.jobs);
        let preflight = reserved.jobs.iter().try_for_each(|job| job.check_park());
        let op = request.operation;
        let mut state = self.state.lock().unwrap();
        let result = preflight.and_then(|()| park_tabs(&mut state.layout, request, clock()?));
        if let Ok(parked) = &result {
            for gate in &mut gates {
                **gate = true;
            }
            self.feed.parked(parked);
        }
        for id in reserved.tabs {
            state.pending.remove(&id);
        }
        let fingerprint = state.editing.remove(&op).unwrap();
        state
            .decisions
            .insert(op, (fingerprint, result.clone().map(Decision::Parked)));
        result.map(Outcome::ParkedTabs)
    }

    pub fn review_end(
        &self,
        id: TabId,
        expected: Revision,
        scope: ReviewScope,
        slot: &mut Option<Approval>,
    ) -> Result<Outcome, Refusal> {
        let jobs: Vec<_> = {
            let s = self.state.lock().unwrap();
            let tab = s.tab(id)?;
            if tab.revision != expected || !scope.applicable(tab) || s.pending.contains(&id) {
                return Err(Refusal::Stale);
            }
            s.capacity()?;
            scope
                .targets(tab)
                .map(|t| s.jobs[&t.pane].clone())
                .collect()
        };
        if !matches!(scope, ReviewScope::Parked(_)) {
            jobs[0].check_park()?;
        }
        let (review, outcome) = end::Review::issue(id, expected, scope, &jobs)?;
        *slot = Some(Approval::Edit(review));
        Ok(outcome)
    }
    pub fn change(&self, request: Edit, review: Option<end::Review>) -> Result<Outcome, Refusal> {
        if request.instance != self.instance {
            return Err(Refusal::Stale);
        }
        let op = request.operation;
        let fingerprint = digest(&Action::Edit(request));
        let scope = match request.change {
            Change::End { hold, .. } => Some(ReviewScope::Parked(hold)),
            Change::Stop { pane, .. } => Some(ReviewScope::Job(pane)),
            Change::Close { pane, .. } => Some(ReviewScope::Finished(pane)),
            _ => None,
        };
        let jobs: Vec<_> = {
            let mut s = self.state.lock().unwrap();
            if let Some(result) = s.previous(op, Some(fingerprint)) {
                return result;
            }
            s.capacity()?;
            if matches!(
                request.change,
                Change::Arrange(_) | Change::RestoreArrangement { .. }
            ) {
                // No jobs, writer gates, input queues or size leases participate.
                let result = s.rearrange(request);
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
                    self.feed.moved(
                        op,
                        source,
                        destination,
                        &[TabVersion {
                            tab: request.tab,
                            revision: changed.revision,
                        }],
                    );
                }
                s.decisions
                    .insert(op, (fingerprint, result.clone().map(Decision::Tab)));
                return result.map(Outcome::Changed);
            }
            if let Some(scope) = scope {
                let tab = s.tab(request.tab)?;
                if tab.revision != request.expected || !scope.applicable(tab) {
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
            if let Some(ReviewScope::Job(pane) | ReviewScope::Finished(pane)) = scope {
                vec![s.jobs[&pane].clone()]
            } else {
                s.tab(request.tab)?
                    .targets()
                    .map(|t| s.jobs[&t.pane].clone())
                    .collect()
            }
        };
        // Hold every gate through publication. Readers and the parser keep running.
        let mut gates = fence(&jobs);
        let preflight = if matches!(
            request.change,
            Change::Park { .. } | Change::Stop { .. } | Change::Close { .. }
        ) {
            jobs.iter().try_for_each(|job| job.check_park())
        } else {
            Ok(())
        };
        let prepared = preflight.and_then(|()| {
            let now = clock()?;
            let reviewed = if scope.is_some() {
                review.ok_or(Refusal::Denied)?.apply(request, now, &jobs)?
            } else {
                end::Reviewed::Signals(Vec::new())
            };
            Ok((now, reviewed))
        });
        let mut s = self.state.lock().unwrap();
        let receipt = prepared.and_then(|(now, reviewed)| {
            let stops = match reviewed {
                end::Reviewed::Finished(exit) => {
                    let changed = close_pane(&mut s.layout, request, exit)?;
                    *gates[0] = true;
                    self.feed.publish(
                        request.tab,
                        Activity::Closed {
                            operation: op,
                            revision: changed.revision,
                            pane: jobs[0].target.pane,
                        },
                    );
                    return Ok(changed);
                }
                end::Reviewed::Signals(stops) => stops,
            };
            let tab = s
                .layout
                .tabs
                .iter_mut()
                .find(|t| t.id == request.tab)
                .unwrap();
            let single = matches!(scope, Some(ReviewScope::Job(_)));
            let mut changed = if single
                || stops
                    .iter()
                    .any(|s| matches!(s.state, StopState::Blocked | StopState::Unknown))
            {
                // Fence older reviews even on an uncertain signal. A single
                // stop never closes the pane; a partial End retains the hold.
                tab.revision = tab.revision.next()?;
                Changed {
                    instance: self.instance,
                    tab: tab.id,
                    revision: tab.revision,
                    hold: tab.hold,
                    destination: None,
                    closed: None,
                    stops: Vec::new(),
                }
            } else {
                edit(tab, request, now)?
            };
            changed.stops = stops;
            for gate in &mut gates {
                **gate = changed.hold.is_some() || tab.end.is_some();
            }
            let activity = if single {
                Activity::Signal {
                    operation: op,
                    revision: changed.revision,
                    stop: changed.stops[0],
                }
            } else {
                Activity::Changed {
                    operation: op,
                    revision: changed.revision,
                    hold: changed.hold,
                    ended: tab.end.is_some(),
                }
            };
            self.feed.publish(tab.id, activity);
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

#[cfg(test)]
mod tests {
    use super::*;

    fn instance() -> Instance {
        Instance {
            keeper: KeeperId::new(1).unwrap(),
            boot: BootId::new(2).unwrap(),
        }
    }

    #[test]
    fn reviewed_first_shell_owns_the_slot_before_the_layout_is_published() {
        let space = SpaceId::new(1).unwrap();
        let mut state = State::new(instance(), space);
        let check =
            |desk: &State| desk.check_allocation(Revision(0), ShellOrigin::Manual, space, None);
        let op = OperationId::new(1).unwrap();
        let tab = TabId::new(1).unwrap();
        let pane = PaneId::new(1).unwrap();
        check(&state).unwrap();
        state
            .reserve(op, [1; 32], (tab, pane), None, Some(space), None)
            .unwrap();
        assert_eq!(check(&state), Err(Refusal::Conflict));
        state.operations.get_mut(&op).unwrap().dispatch().unwrap();
        assert_eq!(check(&state), Err(Refusal::Conflict));
        // A definitive failed exec does not consume a future manual review.
        state.operations.get_mut(&op).unwrap().finish(None).unwrap();
        state.release(tab);
        check(&state).unwrap();
        assert_eq!(state.previous(op, None), Some(Err(Refusal::LaunchFailed)));
    }

    #[test]
    fn reviewed_new_tab_cannot_reuse_the_in_flight_revision_on_a_populated_desk() {
        let (keeper, _) = selection();
        let mut state = keeper.state.lock().unwrap();
        let space = state.layout.space;
        let layout = state.layout.revision;
        let check = |desk: &State| desk.check_allocation(layout, ShellOrigin::Manual, space, None);
        check(&state).unwrap();
        let tab = TabId::new(42).unwrap();
        let op = OperationId::new(42).unwrap();
        state
            .reserve(
                op,
                [7; 32],
                (tab, PaneId::new(42).unwrap()),
                None,
                Some(space),
                None,
            )
            .unwrap();
        state.operations.get_mut(&op).unwrap().dispatch().unwrap();
        assert_eq!(check(&state), Err(Refusal::Conflict));
        state.operations.get_mut(&op).unwrap().finish(None).unwrap();
        state.release(tab);
        check(&state).unwrap();
    }

    fn selection() -> (Keeper, MoveTabs) {
        let instance = instance();
        let source = SpaceId::new(1).unwrap();
        let destination = SpaceId::new(2).unwrap();
        let mut state = State::new(instance, source);
        create_space(
            &mut state.layout,
            Space {
                id: destination,
                name: "Work".into(),
            },
        )
        .unwrap();
        for n in 1..=2 {
            state.layout.tabs.push(Tab {
                id: TabId::new(n).unwrap(),
                space: None,
                revision: Revision(1),
                root: Target {
                    instance,
                    pane: PaneId::new(n).unwrap(),
                    occupant: Revision(1),
                    run: RunId::new(n).unwrap(),
                    attempt: AttemptId::new(n).unwrap(),
                },
                splits: Vec::new(),
                hold: None,
                end: None,
            });
            state.layout.revision.0 += 1;
        }
        let request = MoveTabs {
            operation: OperationId::new(1).unwrap(),
            instance,
            source,
            destination,
            layout: state.layout.revision,
            tabs: state
                .layout
                .tabs
                .iter()
                .rev()
                .map(|tab| TabVersion {
                    tab: tab.id,
                    revision: tab.revision,
                })
                .collect(),
        };
        (
            Keeper {
                instance,
                state: Mutex::new(state),
                feed: Arc::default(),
                started: std::time::Instant::now(),
                power: power::Control::default(),
                pressure: pressure::Monitor::default(),
            },
            request,
        )
    }

    fn live_selection() -> (Keeper, ParkTabs, Arc<Job>) {
        let instance = instance();
        let source = SpaceId::new(1).unwrap();
        let keeper = Keeper {
            instance,
            state: Mutex::new(State::new(instance, source)),
            feed: Arc::default(),
            started: std::time::Instant::now(),
            power: power::Control::default(),
            pressure: pressure::Monitor::default(),
        };
        let launch = |n| Launch {
            operation: OperationId::new(n).unwrap(),
            instance,
            program: "/bin/cat".into(),
            args: Vec::new(),
            cwd: "/".into(),
            size: Size::DEFAULT,
            cell_pixels: None,
            purpose: None,
        };
        for n in 1..=2 {
            keeper.open(Action::Open(launch(n))).unwrap();
        }
        let placement = {
            let state = keeper.state.lock().unwrap();
            let first = &state.layout.tabs[0];
            Placement {
                tab: first.id,
                expected: first.revision,
                anchor: first.root,
                side: Side::Right,
            }
        };
        let Ok(Outcome::Opened(split)) = keeper.open(Action::Split {
            launch: launch(3),
            placement,
        }) else {
            panic!()
        };
        let job = keeper.job(split).unwrap();
        let request = {
            let state = keeper.state.lock().unwrap();
            ParkTabs {
                operation: OperationId::new(4).unwrap(),
                instance,
                source,
                layout: state.layout.revision,
                seconds: Some(60),
                tabs: state
                    .layout
                    .tabs
                    .iter()
                    .rev()
                    .map(|tab| TabVersion {
                        tab: tab.id,
                        revision: tab.revision,
                    })
                    .collect(),
            }
        };
        (keeper, request, job)
    }

    fn pane_move() -> (Keeper, Arc<Job>, TransferPane, PaneDestination) {
        let (keeper, selection, job) = live_selection();
        let state = keeper.state.lock().unwrap();
        let tab = (1..)
            .map(|n| TabId::new(n).unwrap())
            .find(|id| !tab_id_in_use(&state.layout, *id))
            .unwrap();
        let request = TransferPane {
            instance: keeper.instance,
            operation: selection.operation,
            layout: selection.layout,
            source: selection.tabs[1],
            pane: job.target.pane,
            retire: false,
            destination: PaneDestination::New { tab },
        };
        let other = selection.tabs[0];
        let beside = PaneDestination::Beside {
            tab: other,
            anchor: state.tab(other.tab).unwrap().root.pane,
            side: Side::Below,
        };
        drop(state);
        (keeper, job, request, beside)
    }

    #[test]
    fn in_flight_launch_claims_a_pane_but_failed_exec_only_keeps_the_receipt() {
        let mut state = State::new(instance(), SpaceId::new(1).unwrap());
        for n in 1..=MAX_PANES as u128 {
            state
                .reserve(
                    OperationId::new(n).unwrap(),
                    [0; 32],
                    (TabId::new(n).unwrap(), PaneId::new(n).unwrap()),
                    None,
                    None,
                    None,
                )
                .unwrap();
        }
        let full = state.usage();
        assert_eq!(full.panes.used, full.panes.limit);
        assert_eq!(full.launching, full.panes.used);
        assert_eq!((full.tabs, full.tasks), (0, 0));
        let next = PaneId::new(MAX_PANES as u128 + 1).unwrap();
        assert_eq!(state.check_pane(next), Err(Refusal::Exhausted));
        let first = OperationId::new(1).unwrap();
        state
            .operations
            .get_mut(&first)
            .unwrap()
            .dispatch()
            .unwrap();
        state.release(TabId::new(1).unwrap());
        state
            .operations
            .get_mut(&first)
            .unwrap()
            .finish(None)
            .unwrap();
        let released = state.usage();
        assert_eq!(released.panes.used + 1, full.panes.used);
        assert_eq!(released.operations, full.operations);
        assert_eq!(state.check_pane(next), Ok(()));
    }

    #[test]
    fn transfer_fences_pending_source_existing_and_fresh_destinations() {
        let (keeper, _, mut request, beside) = pane_move();
        let before = keeper.observe(None).unwrap();
        let new = request.destination;
        for (index, (id, destination)) in [
            (request.source.tab, beside),
            (beside.id(), beside),
            (new.id(), new),
        ]
        .into_iter()
        .enumerate()
        {
            request.operation = OperationId::new(index as u128 + 4).unwrap();
            request.destination = destination;
            keeper.state.lock().unwrap().pending.insert(id);
            assert_eq!(keeper.transfer(request), Err(Refusal::Conflict));
            keeper.state.lock().unwrap().release(id);
            assert_eq!(keeper.transfer(request), Err(Refusal::Conflict));
            assert_eq!(keeper.observe(None).unwrap(), before);
        }
    }

    #[test]
    fn transfer_preserves_the_size_lease_and_routes_the_next_event_once() {
        let (keeper, job, request, beside) = pane_move();
        let attach = Action::Attach { target: job.target };
        let Ok(Outcome::Attached { view, .. }) = job.request(attach, Vec::new()) else {
            panic!()
        };
        let grant = Action::Grant {
            view,
            right: Right::Size,
            expected: Revision(0),
        };
        let Ok(Outcome::Granted(lease)) = job.request(grant, Vec::new()) else {
            panic!()
        };
        let Ok(Outcome::TransferredPane(first)) = keeper.transfer(request) else {
            panic!()
        };
        let source = first.destination;
        let Ok(Outcome::Observation(scoped)) = keeper.observe(Some(source.tab)) else {
            panic!()
        };
        let Ok(Outcome::Observation(before)) = keeper.observe(None) else {
            panic!()
        };
        let merge = TransferPane {
            operation: OperationId::new(5).unwrap(),
            source,
            layout: first.layout,
            retire: true,
            destination: beside,
            ..request
        };
        let Ok(Outcome::TransferredPane(second)) = keeper.transfer(merge) else {
            panic!()
        };
        assert_eq!(
            keeper.transfer(request),
            Ok(Outcome::TransferredPane(first))
        );
        assert_eq!(
            keeper.transfer(merge),
            Ok(Outcome::TransferredPane(second.clone()))
        );
        let mut other = merge;
        other.retire = false;
        assert_eq!(keeper.transfer(other), Err(Refusal::Conflict));
        let size = Size { cols: 93, rows: 25 };
        job.request(
            Action::Resize {
                view,
                generation: lease.generation,
                size,
            },
            Vec::new(),
        )
        .unwrap();

        let Ok(Outcome::Events { events, .. }) = keeper.events(before.cursor, edge::Wait::Poll)
        else {
            panic!()
        };
        let activity = Activity::Transferred {
            operation: merge.operation,
            pane: request.pane,
            source: second.source,
            destination: second.destination,
            retired: true,
        };
        assert_eq!(events.len(), 3);
        for (i, id) in [source.tab, beside.id()].into_iter().enumerate() {
            assert_eq!(
                events[i].sequence.0,
                before.cursor.sequence.0 + i as u64 + 1
            );
            assert_eq!(events[i].tab, Some(id));
            assert_eq!(events[i].activity, activity);
        }
        assert_eq!(events[2].tab, Some(beside.id()));
        assert!(matches!(events[2].activity, Activity::Program(p)
            if p.target == job.target && p.size == size));
        let Ok(Outcome::Events { events: last, .. }) =
            keeper.events(scoped.cursor, edge::Wait::Poll)
        else {
            panic!()
        };
        assert_eq!(last, events[..1]);
        assert_eq!(keeper.observe(Some(source.tab)), Err(Refusal::Missing));
        let Ok(Outcome::Observation(after)) = keeper.observe(Some(beside.id())) else {
            panic!()
        };
        assert_eq!(after.layout.retired, Some(Vec::new()));
        let mut state = keeper.state.lock().unwrap();
        let location = state.resolve(Selector::Task(job.task)).unwrap();
        assert_eq!(location.tab, beside.id());
        assert_eq!(location.target, job.target);
        let pane = (1..)
            .map(|n| PaneId::new(n).unwrap())
            .find(|id| !state.jobs.contains_key(id))
            .unwrap();
        assert_eq!(
            state.reserve(
                OperationId::new(6).unwrap(),
                [0; 32],
                (source.tab, pane),
                None,
                None,
                None,
            ),
            Err(Refusal::Conflict)
        );
    }

    #[test]
    fn park_group_checks_the_last_split_and_replays_one_ordered_decision() {
        let (keeper, mut request, split) = live_selection();
        let submit = |request: &ParkTabs| keeper.park_group(Action::ParkTabs(request.clone()));
        let Ok(Outcome::Observation(before)) = keeper.observe(None) else {
            panic!()
        };
        for (index, right) in [Right::Write, Right::Size].into_iter().enumerate() {
            let attach = Action::Attach {
                target: split.target,
            };
            let Ok(Outcome::Attached { view, .. }) = split.request(attach, Vec::new()) else {
                panic!()
            };
            let grant = Action::Grant {
                view,
                right,
                expected: Revision(0),
            };
            assert!(matches!(
                split.request(grant, Vec::new()),
                Ok(Outcome::Granted(_))
            ));
            assert!(matches!(submit(&request), Err(Refusal::Conflict)));
            split.request(Action::Detach { view }, Vec::new()).unwrap();
            assert!(matches!(submit(&request), Err(Refusal::Conflict)));
            assert_eq!(keeper.state.lock().unwrap().layout, before.layout);
            request.operation = OperationId::new(5 + index as u128).unwrap();
        }

        let Ok(Outcome::ParkedTabs(parked)) = submit(&request) else {
            panic!()
        };
        assert!(matches!(submit(&request), Ok(Outcome::ParkedTabs(replay)) if replay == parked));
        let mut reversed = request.clone();
        reversed.tabs.reverse();
        assert!(matches!(submit(&reversed), Err(Refusal::Conflict)));
        let Ok(Outcome::Events { events, .. }) = keeper.events(before.cursor, edge::Wait::Poll)
        else {
            panic!()
        };
        assert_eq!(events.len(), request.tabs.len());
        for (index, event) in events.iter().enumerate() {
            let member = request.tabs[index];
            assert_eq!(event.tab, Some(member.tab));
            assert_eq!(
                event.sequence.0,
                before.cursor.sequence.0 + index as u64 + 1
            );
            assert_eq!(
                event.activity,
                Activity::Changed {
                    operation: request.operation,
                    revision: member.revision.next().unwrap(),
                    hold: Some(parked.hold),
                    ended: false,
                }
            );
        }

        let first = parked.tabs[0];
        let recover = Edit {
            operation: OperationId::new(7).unwrap(),
            instance: request.instance,
            tab: first.tab,
            expected: first.revision,
            change: Change::Recover {
                hold: parked.hold.operation,
            },
        };
        keeper.change(recover, None).unwrap();
        let state = keeper.state.lock().unwrap();
        assert!(state.tab(first.tab).unwrap().hold.is_none());
        assert_eq!(
            state.tab(parked.tabs[1].tab).unwrap().hold,
            Some(parked.hold)
        );
        drop(state);
        assert!(*split.parked.read().unwrap());
        assert!(matches!(submit(&request), Ok(Outcome::ParkedTabs(replay)) if replay == parked));
    }

    #[test]
    fn park_group_fences_all_members_but_rechecks_unrelated_layout_changes() {
        let (keeper, request, split) = live_selection();
        let action = Action::ParkTabs(request.clone());
        let reserved = keeper
            .state
            .lock()
            .unwrap()
            .reserve_park(&request, digest(&action))
            .unwrap();
        assert!(matches!(keeper.park_group(action), Err(Refusal::Busy)));
        for (index, member) in request.tabs.iter().enumerate() {
            let single = Edit {
                operation: OperationId::new(5 + index as u128).unwrap(),
                instance: request.instance,
                tab: member.tab,
                expected: member.revision,
                change: Change::Park { seconds: None },
            };
            assert!(matches!(
                keeper.change(single, None),
                Err(Refusal::Conflict)
            ));
        }
        keeper
            .create(Action::CreateSpace {
                operation: OperationId::new(7).unwrap(),
                instance: request.instance,
                name: "Other".into(),
            })
            .unwrap();
        // The running operation still occupies one slot, not one per tab.
        let mut stale = request.clone();
        for n in 8..=MAX_OPERATIONS {
            stale.operation = OperationId::new(n as u128).unwrap();
            assert!(matches!(
                keeper.park_group(Action::ParkTabs(stale.clone())),
                Err(Refusal::Stale)
            ));
        }
        let used = keeper.state.lock().unwrap().usage();
        assert_eq!(used.operations.used, used.operations.limit);
        assert_eq!(
            (used.tabs, used.tasks, used.panes.used, used.launching),
            (2, 3, 3, 0)
        );
        stale.operation = OperationId::new(MAX_OPERATIONS as u128 + 1).unwrap();
        assert!(matches!(
            keeper.park_group(Action::ParkTabs(stale)),
            Err(Refusal::Exhausted)
        ));
        let Ok(Outcome::Observation(before)) = keeper.observe(None) else {
            panic!()
        };
        assert!(matches!(
            keeper.park_reserved(request.clone(), reserved),
            Err(Refusal::Stale)
        ));
        let Ok(Outcome::Observation(after)) = keeper.observe(None) else {
            panic!()
        };
        assert_eq!(after, before);
        assert!(!*split.parked.read().unwrap());
        let state = keeper.state.lock().unwrap();
        assert!(state.pending.is_empty());
        assert!(matches!(
            state.previous(request.operation, None),
            Some(Err(Refusal::Stale))
        ));
    }

    #[test]
    fn pending_member_fences_every_tab_and_the_refusal_survives_release() {
        let (keeper, request) = selection();
        let last = request.tabs[1].tab;
        let before = {
            let mut state = keeper.state.lock().unwrap();
            state.pending.insert(last);
            state.layout.clone()
        };
        let submit = || keeper.move_group(Action::MoveTabs(request.clone()));
        assert!(matches!(submit(), Err(Refusal::Conflict)));
        keeper.state.lock().unwrap().release(last);
        assert!(matches!(submit(), Err(Refusal::Conflict)));
        assert_eq!(keeper.state.lock().unwrap().layout, before);
        let after = EventCursor {
            keeper: keeper.instance.keeper,
            tab: None,
            sequence: Revision(0),
        };
        assert!(
            matches!(keeper.events(after, edge::Wait::Poll), Ok(Outcome::Events { events, .. }) if events.is_empty())
        );
    }

    #[test]
    fn last_decision_slot_commits_the_group_once_and_replays_in_order() {
        let (keeper, request) = selection();
        let submit = |request: &MoveTabs| keeper.move_group(Action::MoveTabs(request.clone()));
        let mut stale = request.clone();
        stale.layout = Revision(1);
        for id in 2..=MAX_OPERATIONS {
            stale.operation = OperationId::new(id as u128).unwrap();
            assert!(matches!(submit(&stale), Err(Refusal::Stale)));
        }
        let Ok(Outcome::MovedTabs(moved)) = submit(&request) else {
            panic!()
        };
        assert!(matches!(submit(&request), Ok(Outcome::MovedTabs(replay)) if replay == moved));
        let inspected = keeper
            .state
            .lock()
            .unwrap()
            .previous(request.operation, None);
        assert!(matches!(inspected, Some(Ok(Outcome::MovedTabs(prior))) if prior == moved));
        let mut reordered = request.clone();
        reordered.tabs.reverse();
        assert!(matches!(submit(&reordered), Err(Refusal::Conflict)));
        reordered.operation = OperationId::new(MAX_OPERATIONS as u128 + 1).unwrap();
        assert!(matches!(submit(&reordered), Err(Refusal::Exhausted)));

        let after = EventCursor {
            keeper: keeper.instance.keeper,
            tab: None,
            sequence: Revision(0),
        };
        let Ok(Outcome::Events { events, .. }) = keeper.events(after, edge::Wait::Poll) else {
            panic!()
        };
        assert_eq!(events.len(), request.tabs.len());
        for (index, event) in events.iter().enumerate() {
            let member = request.tabs[index];
            assert_eq!(event.sequence, Revision(index as u64 + 1));
            assert_eq!(event.tab, Some(member.tab));
            assert!(
                matches!(event.activity, Activity::Moved { operation, source, destination, revision }
                if operation == request.operation && source == request.source &&
                   destination == request.destination && revision == member.revision.next().unwrap())
            );
        }
    }
}
