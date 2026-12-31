//! Layout publication locks the desk before the journal. Terminal owners
//! only touch the journal on size, exit or EOF transitions. Subscribers never
//! wait with the desk locked and serialization happens after both locks drop.
mod reviews;
use super::*;
use gentrix_core::layout::{tab_id_in_use, transfer_pane};
use std::{collections::VecDeque, sync::Condvar, time::Duration};

const RETAIN: usize = 256;
const PAGE: usize = 64;

#[derive(Default)]
struct Journal {
    sequence: Revision,
    history: VecDeque<Event>,
    compacted: BTreeMap<TabId, Revision>,
    programs: BTreeMap<PaneId, (TabId, Program)>,
    subscribers: edge::Edge,
    reviews: reviews::Reviews,
}

impl Journal {
    fn append(&mut self, tab: Option<TabId>, activity: Activity) {
        if let Activity::Changed {
            operation,
            revision,
            hold,
            ..
        } = activity
        {
            self.reviews.change(tab.unwrap(), operation, revision, hold);
        }
        if self.history.len() == RETAIN {
            let lost = self.history.pop_front().unwrap();
            if let Some(id) = lost.tab {
                self.compacted.insert(id, lost.sequence);
            }
        }
        self.sequence.0 += 1;
        self.history.push_back(Event {
            sequence: self.sequence,
            tab,
            activity,
        });
        self.subscribers.notify();
    }

    fn lost(&self, cursor: EventCursor) -> bool {
        match cursor.tab {
            Some(tab) => self
                .compacted
                .get(&tab)
                .is_some_and(|&last| last > cursor.sequence),
            None => self.sequence.0 - cursor.sequence.0 > self.history.len() as u64,
        }
    }
}

#[derive(Default)]
pub(super) struct Feed {
    journal: Mutex<Journal>,
    changed: Condvar,
}

impl Feed {
    pub fn created(&self, operation: OperationId, space: SpaceId) {
        self.journal
            .lock()
            .unwrap()
            .append(None, Activity::SpaceCreated { operation, space });
        self.changed.notify_all();
    }

    pub fn publish(&self, tab: TabId, activity: Activity) {
        let mut journal = self.journal.lock().unwrap();
        if let Activity::Opened { program, .. } = activity {
            journal.programs.insert(program.target.pane, (tab, program));
        }
        journal.append(Some(tab), activity);
        drop(journal);
        self.changed.notify_all();
    }

    pub fn moved(
        &self,
        operation: OperationId,
        source: SpaceId,
        destination: SpaceId,
        tabs: &[TabVersion],
    ) {
        self.group(tabs, |revision| Activity::Moved {
            operation,
            revision,
            source,
            destination,
        });
    }

    pub fn transfer(
        &self,
        layout: &mut Layout,
        request: TransferPane,
    ) -> Result<TransferredPane, Refusal> {
        // The desk is already locked. No size/exit/EOF transition can race
        // the cutover or appear between the two scoped notifications.
        let mut journal = self.journal.lock().unwrap();
        let receipt = transfer_pane(layout, request)?;
        let activity = Activity::Transferred {
            operation: request.operation,
            pane: request.pane,
            source: receipt.source,
            destination: receipt.destination,
            retired: request.retire,
        };
        journal.programs.get_mut(&request.pane).unwrap().0 = receipt.destination.tab;
        journal.append(Some(receipt.source.tab), activity);
        journal.append(Some(receipt.destination.tab), activity);
        drop(journal);
        self.changed.notify_all();
        Ok(receipt)
    }

    pub fn parked(&self, receipt: &ParkedTabs) {
        self.group(&receipt.tabs, |revision| Activity::Changed {
            operation: receipt.hold.operation,
            revision,
            hold: Some(receipt.hold),
            ended: false,
        });
    }

    fn group(&self, tabs: &[TabVersion], activity: impl Fn(Revision) -> Activity) {
        // Program transitions can race layout changes. Hold the journal
        // across the entire group so they cannot split its event sequence.
        let mut journal = self.journal.lock().unwrap();
        for member in tabs {
            journal.append(Some(member.tab), activity(member.revision));
        }
        drop(journal);
        self.changed.notify_all();
    }

    // Called under the desk lock for the same membership cut as Tabs. The
    // journal survives event compaction; an unavailable owner never rebinds.
    pub fn unavailable(&self) -> Vec<Program> {
        self.journal
            .lock()
            .unwrap()
            .programs
            .values()
            .filter_map(|(_, program)| program.owner_loss.map(|_| *program))
            .collect()
    }

    pub fn owner_lost(&self, target: Target, loss: OwnerLoss) {
        let mut journal = self.journal.lock().unwrap();
        let (tab, program) = journal.programs.get_mut(&target.pane).unwrap();
        if program.target != target || program.owner_loss.is_some() {
            return;
        }
        program.owner_loss = Some(loss);
        let (tab, last) = (*tab, *program);
        journal.append(Some(tab), Activity::Program(last));
        drop(journal);
        self.changed.notify_all();
    }

    pub fn program(&self, next: Program) {
        let mut journal = self.journal.lock().unwrap();
        let (tab, current) = journal.programs.get_mut(&next.target.pane).unwrap();
        *current = next;
        let tab = *tab;
        journal.append(Some(tab), Activity::Program(next));
        drop(journal);
        self.changed.notify_all();
    }
}

enum Wait<'a> {
    Bounded(Duration),
    Change(&'a Channel),
}

impl Keeper {
    pub fn observe(&self, tab: Option<TabId>) -> Result<Outcome, Refusal> {
        let state = self.state.lock().unwrap();
        let live = &state.layout;
        let layout = if let Some(id) = tab {
            let selected = live
                .tabs
                .iter()
                .find(|t| t.id == id)
                .ok_or(Refusal::Missing)?;
            let closed: Vec<_> = live
                .closed
                .iter()
                .filter(|p| p.tab == id)
                .copied()
                .collect();
            Layout {
                instance: live.instance,
                space: live.space,
                spaces: live
                    .spaces
                    .iter()
                    .filter(|s| {
                        Some(s.id) == selected.space || closed.iter().any(|p| p.space == s.id)
                    })
                    .cloned()
                    .collect(),
                revision: selected.revision,
                tabs: vec![selected.clone()],
                // Preserve the compatibility marker, not other tabs' IDs.
                retired: live.retired.as_ref().map(|_| Vec::new()),
                tasks: live
                    .tasks
                    .iter()
                    .filter(|binding| {
                        selected.targets().any(|t| t.run == binding.run)
                            || closed.iter().any(|p| p.target.run == binding.run)
                    })
                    .copied()
                    .collect(),
                closed,
            }
        } else {
            live.clone()
        };
        let journal = self.feed.journal.lock().unwrap();
        let programs = layout
            .tabs
            .iter()
            .flat_map(Tab::targets)
            .chain(layout.closed.iter().map(|closed| closed.target))
            .map(|target| journal.programs[&target.pane].1)
            .collect();
        let cursor = EventCursor {
            keeper: self.instance.keeper,
            tab,
            sequence: journal.sequence,
        };
        Ok(Outcome::Observation(Box::new(Observation {
            cursor,
            layout,
            programs,
        })))
    }

    pub fn events(&self, after: EventCursor, millis: u32) -> Result<Outcome, Refusal> {
        if millis > 5000 {
            return Err(Refusal::Invalid);
        }
        self.event_page(after, Wait::Bounded(Duration::from_millis(millis.into())))
    }

    pub fn follow_events(&self, after: EventCursor, channel: &Channel) -> Result<Outcome, Refusal> {
        self.event_page(after, Wait::Change(channel))
    }

    fn event_page(&self, mut after: EventCursor, wait: Wait<'_>) -> Result<Outcome, Refusal> {
        if after.keeper != self.instance.keeper {
            return Err(Refusal::Stale);
        }
        // A cursor acquired before retirement still needs its final event.
        if let Some(id) = after.tab
            && !tab_id_in_use(&self.state.lock().unwrap().layout, id)
        {
            return Err(Refusal::Missing);
        }
        let journal = self.feed.journal.lock().unwrap();
        if after.sequence > journal.sequence {
            return Err(Refusal::Gap);
        }
        let matches = |event: &Event| {
            event.sequence > after.sequence && (after.tab.is_none() || after.tab == event.tab)
        };
        let pending = |j: &Journal| {
            !j.lost(after)
                && !j
                    .history
                    .iter()
                    .rev()
                    .take_while(|e| e.sequence > after.sequence)
                    .any(matches)
        };
        let journal = match wait {
            Wait::Bounded(duration) => {
                self.feed
                    .changed
                    .wait_timeout_while(journal, duration, |j| pending(j))
                    .unwrap()
                    .0
            }
            Wait::Change(channel) => {
                let mut journal = journal;
                while pending(&journal) {
                    let wake = journal.subscribers.listen()?;
                    drop(journal);
                    channel
                        .wait_for_change(&wake)
                        .map_err(|_| Refusal::Offline)?;
                    journal = self.feed.journal.lock().unwrap();
                    // A different tab may have advanced the shared journal.
                    // Recheck loss and scope before exposing any cursor.
                }
                journal
            }
        };
        if journal.lost(after) {
            return Err(Refusal::Gap);
        }
        let events: Vec<_> = journal
            .history
            .iter()
            .filter(|e| matches(e))
            .take(PAGE)
            .copied()
            .collect();
        after.sequence = if events.len() == PAGE {
            events.last().unwrap().sequence
        } else {
            journal.sequence
        };
        Ok(Outcome::Events {
            cursor: after,
            events,
        })
    }
}
