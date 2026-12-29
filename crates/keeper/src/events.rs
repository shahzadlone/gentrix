//! Layout publication locks the desk before the journal. Terminal owners
//! only touch the journal on size, exit or EOF transitions. Subscribers never
//! wait with the desk locked and serialization happens after both locks drop.
use super::*;
use std::{collections::VecDeque, sync::Condvar, time::Duration};

const RETAIN: usize = 256;
const PAGE: usize = 64;

#[derive(Default)]
struct Journal {
    sequence: Revision,
    history: VecDeque<Event>,
    compacted: BTreeMap<TabId, Revision>,
    programs: BTreeMap<PaneId, (TabId, Program)>,
}

impl Journal {
    fn append(&mut self, tab: Option<TabId>, activity: Activity) {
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

impl Keeper {
    pub fn observe(&self, tab: Option<TabId>) -> Result<Outcome, Refusal> {
        let state = self.state.lock().unwrap();
        let mut layout = state.layout.clone();
        if let Some(id) = tab {
            layout.tabs.retain(|t| t.id == id);
            let selected = layout.tabs.first().ok_or(Refusal::Missing)?;
            layout
                .tasks
                .retain(|binding| selected.targets().any(|t| t.run == binding.run));
            layout.spaces.retain(|s| Some(s.id) == selected.space);
            layout.revision = selected.revision;
        }
        let journal = self.feed.journal.lock().unwrap();
        let programs = layout
            .tabs
            .iter()
            .flat_map(Tab::targets)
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

    pub fn events(&self, mut after: EventCursor, millis: u32) -> Result<Outcome, Refusal> {
        if millis > 5000 {
            return Err(Refusal::Invalid);
        }
        if after.keeper != self.instance.keeper {
            return Err(Refusal::Stale);
        }
        if let Some(id) = after.tab
            && !self
                .state
                .lock()
                .unwrap()
                .layout
                .tabs
                .iter()
                .any(|t| t.id == id)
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
        let (journal, _) = self
            .feed
            .changed
            .wait_timeout_while(journal, Duration::from_millis(millis.into()), |j| {
                !j.lost(after)
                    && !j
                        .history
                        .iter()
                        .rev()
                        .take_while(|e| e.sequence > after.sequence)
                        .any(matches)
            })
            .unwrap();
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
