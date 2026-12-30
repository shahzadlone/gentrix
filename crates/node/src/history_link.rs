//! A private, immutable route back to a user-selected Gents document. No
//! transcript, prompts, launch parameters, approvals or input grants here.
use super::*;
use gentrix_local::history_binding;
use std::collections::HashMap;

// Rebuilt from validated operations. Read the exact receipt from the catalog
// rather than caching native identifiers or writing another last-session file.
pub(super) type Index = HashMap<(KeeperId, TaskId), OperationId>;

pub(super) fn valid(link: &GentsLink, operation: OperationId, intent: &Intent) -> bool {
    link.operation == operation
        && link.target.instance == intent.instance
        && link.target.occupant.0 != 0
        && link.tab_revision.0 != 0
        && gents::valid_entry(&link.entry)
        && history_binding(link) == intent.digest
}

fn matches(link: &GentsLink, layout: &Layout) -> bool {
    layout.instance == link.target.instance
        && layout
            .tasks
            .iter()
            .any(|b| b.task == link.task && b.run == link.target.run && b.project == link.project)
        && layout.tabs.iter().any(|t| {
            t.id == link.tab
                && t.revision == link.tab_revision
                && t.space.unwrap_or(layout.space) == link.space
                && t.hold.is_none()
                && t.end.is_none()
                && t.targets().any(|target| target == link.target)
        })
}

pub(super) fn get(
    storage: &mut admission::Storage,
    instance: Instance,
    task: TaskId,
    target: Target,
) -> io::Result<Decision> {
    let Some(&operation) = storage.links.get(&(target.instance.keeper, task)) else {
        return Ok(Decision::Known(Outcome::Refused(Refusal::Missing)));
    };
    let Decision::Known(Outcome::GentsLinked(link)) =
        lookup(&mut storage.db, instance, operation, None)?
    else {
        return Err(io::ErrorKind::InvalidData.into());
    };
    Ok(Decision::Known(
        if link.task == task && link.target == target {
            Outcome::GentsLinked(link)
        } else {
            Outcome::Refused(Refusal::Stale)
        },
    ))
}

pub(super) fn prior(
    storage: &mut admission::Storage,
    instance: Instance,
    operation: OperationId,
    hash: [u8; 32],
) -> io::Result<Decision> {
    if !storage.db.contains(operation) {
        return Ok(Decision::Known(Outcome::Unreserved {
            operation,
            instance,
        }));
    }
    let intent = Intent {
        history_link: true,
        ..Intent::new(instance, hash)
    };
    lookup(&mut storage.db, instance, operation, Some(&intent))
}

pub(super) fn save(
    storage: &mut admission::Storage,
    instance: Instance,
    link: Box<GentsLink>,
    check: bool,
) -> io::Result<Decision> {
    let operation = link.operation;
    let key = (instance.keeper, link.task);
    let conflict = Decision::Known(Outcome::Refused(Refusal::Conflict));
    if storage.db.contains(operation) {
        return if check {
            Ok(conflict)
        } else {
            prior(storage, instance, operation, history_binding(&link))
        };
    }
    if storage.links.contains_key(&key) {
        return Ok(conflict);
    }
    if journal::limits(storage.db.remaining()).ordinary_remaining == 0 {
        return Ok(Decision::Known(Outcome::Refused(Refusal::Exhausted)));
    }
    if !storage
        .snapshot()?
        .is_some_and(|cut| matches(&link, &cut.layout))
    {
        return Ok(Decision::Known(Outcome::Refused(Refusal::Stale)));
    }
    if check {
        return Ok(Decision::Known(Outcome::Unreserved {
            operation,
            instance,
        }));
    }
    let intent = Intent {
        history_link: true,
        ..Intent::new(instance, history_binding(&link))
    };
    let outcome = Outcome::GentsLinked(link);
    if !storage.db.decide(
        &operation.to_string(),
        &serde_json::to_string(&intent)?,
        &serde_json::to_string(&outcome)?,
    )? {
        return Err(io::ErrorKind::InvalidData.into());
    }
    storage.links.insert(key, operation);
    Ok(Decision::Known(outcome))
}

pub(super) fn run(
    client: &Channel,
    writer: &Writer,
    peer: &mut Peer,
    link: Box<GentsLink>,
    check: bool,
) -> Result<Outcome, Refusal> {
    if link.target.instance != peer.instance {
        return Err(Refusal::Stale);
    }
    let known = |txn| match writer.apply(txn)? {
        Decision::Known(result) => Ok(result),
        _ => unreachable!(),
    };
    // An acknowledgement can be lost just before Gents goes offline. Never
    // depend on another issuer read to recover an already committed result.
    if !check {
        let answer = known(Transaction::HistoryLookup(
            link.operation,
            history_binding(&link),
        ))?;
        if !matches!(answer, Outcome::Unreserved { .. }) {
            return Ok(answer);
        }
    }
    if let Err(issue) = gents::verify_entry(client, &link.entry) {
        return Ok(Outcome::GentsUnavailable(issue));
    }
    // No writer or keeper lock while querying the issuer. Require both the
    // live observed placement and the serialized checkpoint after that read.
    let action = Action::Observe {
        tab: Some(link.tab),
    };
    match peer.call(action, &[]).map_err(|_| Refusal::Offline)? {
        Outcome::Observation(cut)
            if matches(&link, &cut.layout)
                && cut.programs.iter().any(|p| {
                    p.target == link.target && p.exit.is_none() && p.owner_loss.is_none() && !p.eof
                }) =>
        {
            known(Transaction::HistoryLink(link, check))
        }
        Outcome::Refused(Refusal::Unsupported) => Err(Refusal::Unsupported),
        _ => Err(Refusal::Stale),
    }
}
