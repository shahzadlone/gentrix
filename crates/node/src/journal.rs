//! The limits overlap: reviewed End can use ordinary slots, but not the
//! final recovery reserve. A receipt update never needs a new slot.
use super::*;
use gentrix_catalog::CAPACITY;
use gentrix_core::layout::MAX_PANES;
use std::collections::HashMap;

#[cfg(test)]
mod tests;

// Hold → operation. A late duplicate refusal must not free a newer attempt.
pub(super) type Rescues = HashMap<OperationId, OperationId>;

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
) -> Result<Option<OperationId>, Refusal> {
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
    if rescues.contains_key(&hold) {
        return Err(Refusal::Busy);
    }
    Ok(recovery.then_some(hold))
}

pub(super) fn reserve(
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
        Ok(hold) => hold,
        Err(reason) => return Ok(Decision::Known(Outcome::Refused(reason))),
    };
    let json = serde_json::to_string(&intent)?;
    if !db.reserve(&operation.to_string(), &json)? {
        // This writer exclusively owns the catalog and its key index.
        return Err(io::ErrorKind::InvalidData.into());
    }
    if let Some(hold) = intent.rescue {
        rescues.insert(hold, operation);
    }
    Ok(Decision::Dispatch(json))
}
