//! A signal receipt is not a tombstone. Only the authoritative layout can
//! attest an End or a removal. Save that fact in the same catalog write as
//! the receipt, while keeping the public Changed reply and retry unchanged.
use super::*;
use std::collections::{BTreeMap, BTreeSet};

// No review ID or authority survives a restart. A reservation can warn
// about an exact prior selection; it cannot prove dispatch or delivery.
#[derive(Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(super) struct Scope {
    tab: TabId,
    revision: Revision,
    action: Selection,
}

#[derive(Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
enum Selection {
    End(OperationId),
    Stop(PaneId),
    Remove(PaneId),
}

impl Scope {
    pub(super) fn from_edit(edit: Edit) -> Option<Self> {
        let action = match edit.change {
            Change::End { hold, .. } => Selection::End(hold),
            Change::Stop { pane, .. } => Selection::Stop(pane),
            Change::Close { pane, .. } => Selection::Remove(pane),
            _ => return None,
        };
        Some(Self {
            tab: edit.tab,
            revision: edit.expected,
            action,
        })
    }

    fn accepts(self, outcome: &Outcome, terminal: Option<Final>) -> bool {
        let Outcome::Changed(c) = outcome else {
            return matches!(outcome, Outcome::Refused(_));
        };
        if c.tab != self.tab || self.revision.next() != Ok(c.revision) || c.destination.is_some() {
            return false;
        }
        match (self.action, terminal) {
            (Selection::End(_), Some(Final::Ended)) => true,
            (Selection::End(hold), None) => {
                c.hold.is_some_and(|h| h.operation == hold)
                    && c.stops
                        .iter()
                        .any(|s| matches!(s.state, StopState::Unknown | StopState::Blocked))
            }
            (Selection::Remove(pane), Some(Final::Removed(r))) => pane == r.target.pane,
            (Selection::Stop(pane), None) => {
                c.hold.is_none() && c.stops.len() == 1 && c.stops[0].pane == pane
            }
            _ => false,
        }
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct FinalReceipt<C = Changed> {
    operation: OperationId,
    digest: [u8; 32],
    changed: C,
    effect: Final,
}

#[derive(Serialize, Deserialize, Clone, Copy)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
pub(super) enum Final {
    Ended,
    Removed(ClosedPane),
}

fn invalid() -> io::Error {
    io::ErrorKind::InvalidData.into()
}

fn complete(change: &Changed) -> bool {
    change.hold.is_none()
        && change.destination.is_none()
        && change.closed.is_none()
        && !change.stops.is_empty()
        && change
            .stops
            .iter()
            .all(|s| matches!(s.state, StopState::Exited | StopState::Requested))
}

impl Final {
    fn verify(self, op: OperationId, change: &Changed) -> io::Result<()> {
        let valid = match self {
            Self::Ended => {
                let mut seen = BTreeSet::new();
                change.revision.0 >= 3
                    && complete(change)
                    && change.stops.len() <= gentrix_core::layout::MAX_PANES
                    && change.stops.iter().all(|s| seen.insert(s.pane))
            }
            Self::Removed(entry) => {
                entry.operation == op
                    && entry.tab == change.tab
                    && entry.target.instance == change.instance
                    && entry.revision == change.revision
                    && Some(entry.target.pane) == change.closed
            }
        };
        valid.then_some(()).ok_or_else(invalid)
    }
}

pub(super) fn seal(
    op: OperationId,
    intent: &Intent,
    result: &Outcome,
    layout: Option<&Layout>,
) -> io::Result<String> {
    let mut terminal = None;
    if let Outcome::Changed(change) = result
        && (!change.stops.is_empty() || change.closed.is_some())
    {
        let layout = layout.ok_or_else(invalid)?;
        if let Some(pane) = change.closed {
            let entry = layout
                .closed
                .iter()
                .find(|c| c.target.pane == pane)
                .ok_or_else(invalid)?;
            terminal = Some(Final::Removed(*entry));
        } else if let Some(tab) = layout
            .tabs
            .iter()
            .find(|t| t.id == change.tab && t.end == Some(op))
        {
            if tab.revision != change.revision
                || !tab
                    .targets()
                    .map(|t| t.pane)
                    .eq(change.stops.iter().map(|s| s.pane))
            {
                return Err(invalid());
            }
            terminal = Some(Final::Ended);
        }
    }
    if intent
        .retirement
        .is_some_and(|scope| !scope.accepts(result, terminal))
    {
        return Err(invalid());
    }
    if let (Outcome::Changed(change), Some(effect)) = (result, terminal) {
        effect.verify(op, change)?;
        return Ok(serde_json::to_string(&FinalReceipt {
            operation: op,
            digest: intent.digest,
            changed: change,
            effect,
        })?);
    }
    Ok(serde_json::to_string(result)?)
}

pub(super) fn read(
    body: &str,
    intent: &Intent,
    operation: OperationId,
) -> io::Result<(Outcome, Option<Final>)> {
    let (result, terminal) = match decode::<Outcome>(body.as_bytes()) {
        Ok(result) => (result, None),
        Err(_) => {
            let record: FinalReceipt = decode(body.as_bytes()).map_err(|_| invalid())?;
            if record.operation != operation || record.digest != intent.digest {
                return Err(invalid());
            }
            record.effect.verify(operation, &record.changed)?;
            (Outcome::Changed(record.changed), Some(record.effect))
        }
    };
    validate_receipt(&result, intent, operation)?;
    if intent
        .retirement
        .is_some_and(|scope| !scope.accepts(&result, terminal))
    {
        return Err(invalid());
    }
    Ok((result, terminal))
}

// Pane IDs are never reused in one keeper, including after transfer. Only
// retain decisions for occupants present in the selected cold checkpoint.
#[derive(Default)]
pub(super) struct History(BTreeMap<PaneId, (Revision, LaterDecision)>);

impl History {
    pub(super) fn unresolved(&mut self, layout: &Layout, operation: OperationId, scope: Scope) {
        let Some(tab) = layout
            .tabs
            .iter()
            .find(|t| t.id == scope.tab && t.revision == scope.revision)
        else {
            return;
        };
        let selection = match scope.action {
            Selection::End(hold) => ReviewScope::Parked(hold),
            Selection::Stop(pane) => ReviewScope::Job(pane),
            Selection::Remove(pane) => ReviewScope::Finished(pane),
        };
        if selection.applicable(tab) {
            for target in selection.targets(tab) {
                self.0.entry(target.pane).or_insert((
                    scope.revision,
                    LaterDecision {
                        target,
                        operation,
                        effect: LaterEffect::Unresolved,
                    },
                ));
            }
        }
    }
    pub(super) fn observe(
        &mut self,
        layout: &Layout,
        operation: OperationId,
        change: &Changed,
        terminal: Option<Final>,
    ) -> io::Result<()> {
        if change.instance != layout.instance
            || (change.stops.is_empty() && change.closed.is_none())
        {
            return Ok(());
        }
        let saved = layout.tabs.iter().find(|t| t.id == change.tab);
        // Single-job Stop cannot have multiple members or directly follow a
        // hold. Any other legacy signal receipt is ambiguous, never an End.
        let legacy_end = terminal.is_none()
            && complete(change)
            && (change.stops.len() > 1
                || saved.is_some_and(|t| {
                    t.hold.is_some()
                        && t.revision.next() == Ok(change.revision)
                        && t.targets()
                            .map(|p| p.pane)
                            .eq(change.stops.iter().map(|s| s.pane))
                }));
        let mut record = |pane, effect| -> io::Result<()> {
            let Some((tab, target)) =
                layout
                    .tabs
                    .iter()
                    .filter(|t| t.end.is_none())
                    .find_map(|t| {
                        t.targets()
                            .find(|p| p.pane == pane)
                            .map(|target| (t, target))
                    })
            else {
                return Ok(());
            };
            if let Some(Final::Removed(entry)) = terminal
                && entry.target != target
            {
                return Err(invalid());
            }
            if let LaterEffect::Signal(_) = effect {
                // Signals are not irreversible placement changes. Revisions
                // from different tabs cannot establish their relative age.
                if tab.id != change.tab || tab.revision >= change.revision {
                    return Ok(());
                }
            } else if tab.id == change.tab && tab.revision >= change.revision {
                return Err(invalid());
            }
            let decision = LaterDecision {
                target,
                operation,
                effect,
            };
            if let Some((prior, old)) = self.0.get(&pane) {
                if matches!(old.effect, LaterEffect::Ended | LaterEffect::Removed { .. }) {
                    return if matches!(effect, LaterEffect::Signal(_)) {
                        Ok(())
                    } else {
                        Err(invalid())
                    };
                }
                if matches!(effect, LaterEffect::Signal(_)) && *prior >= change.revision {
                    return Ok(());
                }
            }
            self.0.insert(pane, (change.revision, decision));
            Ok(())
        };
        if let Some(pane) = change.closed {
            let exit = match terminal {
                Some(Final::Removed(entry)) => Some(entry.exit),
                _ => None,
            };
            record(pane, LaterEffect::Removed { exit })?;
        }
        for stop in &change.stops {
            let effect = if legacy_end || matches!(terminal, Some(Final::Ended)) {
                LaterEffect::Ended
            } else {
                LaterEffect::Signal(stop.state)
            };
            record(stop.pane, effect)?;
        }
        Ok(())
    }

    pub(super) fn finish(self) -> Vec<LaterDecision> {
        self.0.into_values().map(|(_, decision)| decision).collect()
    }
}
