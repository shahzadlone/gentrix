//! The limits overlap: reviewed End can use ordinary slots, but not the
//! final recovery reserve. A receipt update never needs a new slot.
use super::*;
use gentrix_catalog::CAPACITY;
use gentrix_core::layout::MAX_PANES;
use std::collections::HashMap;

#[cfg(test)]
mod tests;

// Original reservations named a single-tab hold by ID alone. Keep those
// exclusive even when the recovery is still pending and has no tab receipt.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(untagged, deny_unknown_fields)]
pub(super) enum Rescue {
    Legacy(OperationId),
    Tab { hold: OperationId, tab: TabId },
}

pub(super) type Rescues = HashMap<Rescue, OperationId>;

impl Rescue {
    pub(super) fn hold(self) -> OperationId {
        match self {
            Self::Legacy(hold) | Self::Tab { hold, .. } => hold,
        }
    }

    pub(super) fn occupied(self, rescues: &Rescues) -> bool {
        match self {
            Self::Legacy(hold) => rescues.keys().any(|key| key.hold() == hold),
            Self::Tab { hold, .. } => {
                rescues.contains_key(&self) || rescues.contains_key(&Self::Legacy(hold))
            }
        }
    }

    // A late duplicate refusal must not free a newer attempt or a sibling.
    pub(super) fn release(self, rescues: &mut Rescues, operation: OperationId) {
        if rescues.get(&self) == Some(&operation) {
            rescues.remove(&self);
        }
    }

    pub(super) fn valid_recovery(
        self,
        changed: &Changed,
        operation: OperationId,
        expected: [u8; 32],
    ) -> bool {
        changed.hold.is_none()
            && changed.destination.is_none()
            && changed.closed.is_none()
            && changed.stops.is_empty()
            && changed.revision.0 > 1
            && !matches!(self, Self::Tab { tab, .. } if tab != changed.tab)
            && digest(&Action::Edit(Edit {
                operation,
                instance: changed.instance,
                tab: changed.tab,
                expected: Revision(changed.revision.0 - 1),
                change: Change::Recover { hold: self.hold() },
            })) == expected
    }
}

pub(super) fn limits(remaining: usize) -> Journal {
    Journal {
        capacity: CAPACITY,
        ordinary_remaining: remaining.saturating_sub(2 * MAX_PANES),
        end_remaining: remaining.saturating_sub(MAX_PANES),
        recover_remaining: remaining,
    }
}

fn protected(
    budget: Journal,
    checkpoint: Option<&SavedLayout>,
    edit: Option<Edit>,
    rescues: &Rescues,
) -> Result<Option<Rescue>, Refusal> {
    if budget.ordinary_remaining > 0 {
        return Ok(None);
    }
    let request = edit.ok_or(Refusal::Exhausted)?;
    let (hold, recovery) = match request.change {
        Change::Recover { hold } if budget.recover_remaining > 0 => (hold, true),
        Change::End { hold, .. } if budget.end_remaining > 0 => (hold, false),
        _ => return Err(Refusal::Exhausted),
    };
    // A stale caller cannot burn the reserve with a guessed hold. The saved
    // cut can deny admission, never authorize it: the keeper checks again.
    let tab = checkpoint
        .filter(|c| c.layout.instance == request.instance)
        .and_then(|c| c.layout.tabs.iter().find(|t| t.id == request.tab))
        .filter(|t| t.revision == request.expected)
        .ok_or(Refusal::Stale)?;
    if tab.hold.map(|h| h.operation) != Some(hold) {
        return Err(Refusal::Conflict);
    }
    let key = Rescue::Tab { hold, tab: tab.id };
    if key.occupied(rescues) {
        return Err(Refusal::Busy);
    }
    Ok(recovery.then_some(key))
}

pub(super) fn admit(
    storage: &mut admission::Storage,
    operation: OperationId,
    intent: Intent,
    initial: bool,
    check_only: bool,
    edit: Option<Edit>,
) -> io::Result<Decision> {
    // Check the inventory before dispatch. Native effects need no layout,
    // but must not proceed after storage has diverged.
    let checkpoint = storage.snapshot()?;
    let db = &mut storage.db;
    let instance = intent.instance;
    let initialized = initial && (db.has_operations() || checkpoint.is_some());
    if check_only {
        // Never reconcile, dispatch or manufacture a missing receipt here.
        let answer = if db.contains(operation) || initialized {
            Outcome::Refused(Refusal::Conflict)
        } else if limits(db.remaining()).ordinary_remaining == 0 {
            Outcome::Refused(Refusal::Exhausted)
        } else {
            Outcome::Unreserved {
                operation,
                instance,
            }
        };
        return Ok(Decision::Known(answer));
    }
    if initialized {
        return Ok(Decision::Known(Outcome::Unchanged {}));
    }
    let decision = reserve(
        db,
        &mut storage.rescues,
        checkpoint.as_deref(),
        operation,
        intent,
        edit,
    )?;
    if matches!(decision, Decision::Dispatch(_)) {
        storage.pending.push(PendingOperation {
            operation,
            instance,
            same_keeper: true,
        });
    }
    Ok(decision)
}

fn reserve(
    db: &mut Catalog,
    rescues: &mut Rescues,
    checkpoint: Option<&SavedLayout>,
    operation: OperationId,
    mut intent: Intent,
    edit: Option<Edit>,
) -> io::Result<Decision> {
    if db.contains(operation) {
        return lookup(db, intent.instance, operation, Some(&intent));
    }
    intent.rescue = match protected(limits(db.remaining()), checkpoint, edit, rescues) {
        Ok(key) => key,
        Err(reason) => return Ok(Decision::Known(Outcome::Refused(reason))),
    };
    intent.retirement = edit.and_then(retirement::Scope::from_edit);
    let json = serde_json::to_string(&intent)?;
    if !db.reserve(&operation.to_string(), &json)? {
        // This writer exclusively owns the catalog and its key index.
        return Err(io::ErrorKind::InvalidData.into());
    }
    if let Some(key) = intent.rescue {
        rescues.insert(key, operation);
    }
    Ok(Decision::Dispatch(json))
}
