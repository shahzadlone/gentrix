//! Live keeper state, never a client-supplied layout. A history edge moves
//! between the stacks with its original operation ID and the opposite tree.
use super::{arrange, identify};
use gentrix_protocol::*;
use std::{collections::VecDeque, mem};

const DEPTH: usize = 16;

struct Step {
    operation: OperationId,
    tree: Tab,
}

#[derive(Default)]
pub struct ArrangementHistory {
    current: Option<TabVersion>,
    undo: VecDeque<Step>,
    redo: Vec<Step>,
}

impl ArrangementHistory {
    fn tracks(&self, tab: &Tab) -> bool {
        self.current
            == Some(TabVersion {
                tab: tab.id,
                revision: tab.revision,
            })
    }

    // Any edit outside this sequence, even park followed by recovery, ends
    // the chain. The keeper never reuses a tab ID or rolls revisions back.
    fn edge(
        &self,
        tab: &Tab,
        expected: Revision,
        direction: ArrangementDirection,
    ) -> Result<&Step, Refusal> {
        if tab.revision != expected {
            return Err(Refusal::Stale);
        }
        if tab.end.is_some() {
            return Err(Refusal::Exited);
        }
        if tab.hold.is_some() {
            return Err(Refusal::Conflict);
        }
        if !self.tracks(tab) {
            return Err(Refusal::Missing);
        }
        match direction {
            ArrangementDirection::Undo => self.undo.back(),
            ArrangementDirection::Redo => self.redo.last(),
        }
        .ok_or(Refusal::Missing)
    }

    pub fn review(
        &self,
        tab: &Tab,
        expected: Revision,
        direction: ArrangementDirection,
    ) -> Result<ArrangementReview, Refusal> {
        let step = self.edge(tab, expected, direction)?;
        let mut after = step.tree.clone();
        after.revision = expected.next()?;
        Ok(ArrangementReview {
            after,
            source: step.operation,
            direction,
            undo_depth: self.undo.len(),
            redo_depth: self.redo.len(),
        })
    }

    pub fn apply(&mut self, tab: &mut Tab, edit: Edit) -> Result<(), Refusal> {
        if tab.id != edit.tab || tab.root.instance != edit.instance {
            return Err(Refusal::Stale);
        }
        match edit.change {
            Change::Arrange(action) => {
                let mut next = tab.clone();
                arrange(&mut next, edit.expected, action)?;
                if !self.tracks(tab) {
                    self.undo.clear();
                }
                self.redo.clear();
                if self.undo.len() == DEPTH {
                    self.undo.pop_front();
                }
                // A first rewrite materializes implicit forks. Keep them
                // explicit on undo too, including for subsequent splits.
                identify(tab);
                self.undo.push_back(Step {
                    operation: edit.operation,
                    tree: mem::replace(tab, next),
                });
            }
            Change::RestoreArrangement { direction, source } => {
                if self.edge(tab, edit.expected, direction)?.operation != source {
                    return Err(Refusal::Stale);
                }
                let revision = edit.expected.next()?;
                // All checks precede the swap. Moving the entry also keeps
                // the combined history bound unchanged during undo/redo.
                let mut step = match direction {
                    ArrangementDirection::Undo => self.undo.pop_back().unwrap(),
                    ArrangementDirection::Redo => self.redo.pop().unwrap(),
                };
                mem::swap(tab, &mut step.tree);
                tab.revision = revision;
                match direction {
                    ArrangementDirection::Undo => self.redo.push(step),
                    ArrangementDirection::Redo => self.undo.push_back(step),
                }
            }
            _ => return Err(Refusal::Invalid),
        }
        self.current = Some(TabVersion {
            tab: tab.id,
            revision: tab.revision,
        });
        Ok(())
    }
}
