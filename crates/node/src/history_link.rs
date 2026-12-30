//! Independent, immutable recovery references on the same reviewed task.
//! No transcript, prompts, launch parameters, approvals or input grants.
use super::*;
use gentrix_local::history_binding;
use std::collections::HashMap;

// Rebuilt from validated operations. Read the exact receipt from the catalog
// rather than caching native identifiers or writing another last-session file.
#[derive(Default)]
pub(super) struct Index(HashMap<(KeeperId, TaskId, Kind), Pin>);

struct Pin {
    operation: OperationId,
    target: Target,
    project: Option<ProjectId>,
}

impl Index {
    pub fn remember<T>(&mut self, link: &TaskLink<T>, kind: Kind) -> io::Result<()> {
        let key = (link.target.instance.keeper, link.task, kind);
        let pin = Pin {
            operation: link.operation,
            target: link.target,
            project: link.project,
        };
        if self.0.insert(key, pin).is_some() {
            return Err(io::ErrorKind::InvalidData.into());
        }
        Ok(())
    }

    // Match the occupant and project, not the tab or space at review time.
    // This query never reads a path, native ID or document from the catalog.
    pub fn references(
        &self,
        key: InterruptedKey,
        project: Option<ProjectId>,
    ) -> RecoveryReferences {
        let state = |kind| match self.0.get(&(key.target.instance.keeper, key.task, kind)) {
            Some(pin) if pin.target == key.target && pin.project == project => {
                ReferenceState::Recorded
            }
            Some(_) => ReferenceState::Mismatch,
            None => ReferenceState::Missing,
        };
        RecoveryReferences {
            gents: state(Kind::Gents),
            folder: state(Kind::Folder),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub(super) enum Kind {
    Gents,
    Folder,
}

pub(super) enum Link {
    Gents(Box<GentsLink>),
    Folder(Box<FolderLink>),
}

impl Link {
    fn placement(&self) -> TaskLink<Kind> {
        fn address<T>(link: &TaskLink<T>, entry: Kind) -> TaskLink<Kind> {
            TaskLink {
                operation: link.operation,
                task: link.task,
                target: link.target,
                project: link.project,
                space: link.space,
                tab: link.tab,
                tab_revision: link.tab_revision,
                entry,
            }
        }
        match self {
            Self::Gents(link) => address(link, Kind::Gents),
            Self::Folder(link) => address(link, Kind::Folder),
        }
    }

    fn binding(&self) -> [u8; 32] {
        match self {
            Self::Gents(link) => history_binding(link),
            Self::Folder(link) => gentrix_local::recovery_folder::binding(link),
        }
    }
}

pub(super) fn valid<T>(link: &TaskLink<T>, operation: OperationId, intent: &Intent) -> bool {
    link.operation == operation
        && link.target.instance == intent.instance
        && link.target.occupant.0 != 0
        && link.tab_revision.0 != 0
}

fn matches(link: &TaskLink<Kind>, layout: &Layout) -> bool {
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
    kind: Kind,
) -> io::Result<Decision> {
    let Some(pin) = storage.links.0.get(&(target.instance.keeper, task, kind)) else {
        return Ok(Decision::Known(Outcome::Refused(Refusal::Missing)));
    };
    if pin.target != target {
        return Ok(Decision::Known(Outcome::Refused(Refusal::Stale)));
    }
    let result = lookup(&mut storage.db, instance, pin.operation, None)?;
    let actual = match (&result, kind) {
        (Decision::Known(Outcome::GentsLinked(link)), Kind::Gents) => (link.task, link.target),
        (Decision::Known(Outcome::SavedFolder(link)), Kind::Folder) => (link.task, link.target),
        _ => return Err(io::ErrorKind::InvalidData.into()),
    };
    Ok(if actual == (task, target) {
        result
    } else {
        Decision::Known(Outcome::Refused(Refusal::Stale))
    })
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
    record: Link,
    check: bool,
) -> io::Result<Decision> {
    let link = record.placement();
    let operation = link.operation;
    let key = (instance.keeper, link.task, link.entry);
    let conflict = Decision::Known(Outcome::Refused(Refusal::Conflict));
    if storage.db.contains(operation) {
        return if check {
            Ok(conflict)
        } else {
            prior(storage, instance, operation, record.binding())
        };
    }
    if storage.links.0.contains_key(&key) {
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
        ..Intent::new(instance, record.binding())
    };
    let outcome = match record {
        Link::Gents(link) => Outcome::GentsLinked(link),
        Link::Folder(link) => Outcome::SavedFolder(link),
    };
    if !storage.db.decide(
        &operation.to_string(),
        &serde_json::to_string(&intent)?,
        &serde_json::to_string(&outcome)?,
    )? {
        return Err(io::ErrorKind::InvalidData.into());
    }
    storage.links.remember(&link, link.entry)?;
    Ok(Decision::Known(outcome))
}

// Finish the bounded catalog read before contacting the issuer. The stored
// link is immutable; never accept a second request key from the caller.
pub(super) fn check_gents(
    client: &Channel,
    writer: &Writer,
    task: TaskId,
    target: Target,
) -> Result<Outcome, Refusal> {
    let Decision::Known(result) = writer.apply(Transaction::Linked(task, target, Kind::Gents))?
    else {
        unreachable!()
    };
    let Outcome::GentsLinked(link) = result else {
        return Ok(result);
    };
    Ok(match gents::verify_entry(client, &link.entry) {
        Ok(status) => Outcome::GentsProgress {
            link,
            status: Box::new(status),
        },
        Err(issue) => Outcome::GentsUnavailable(issue),
    })
}

pub(super) fn run(
    client: &Channel,
    writer: &Writer,
    peer: &mut Peer,
    record: Link,
    check: bool,
) -> Result<Outcome, Refusal> {
    let link = record.placement();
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
        let answer = known(Transaction::HistoryLookup(link.operation, record.binding()))?;
        if !matches!(answer, Outcome::Unreserved { .. }) {
            return Ok(answer);
        }
    }
    match &record {
        Link::Gents(link) => {
            if let Err(issue) = gents::verify_entry(client, &link.entry) {
                return Ok(Outcome::GentsUnavailable(issue));
            }
        }
        Link::Folder(link) => {
            let folder = &link.entry;
            if !gentrix_local::recovery_folder::valid(folder) {
                return Err(Refusal::Invalid);
            }
            let inventory = peer
                .call(Action::List {}, &[])
                .map_err(|_| Refusal::Offline)?;
            let (Outcome::Inventory(live) | Outcome::PartialInventory { live, .. }) = inventory
            else {
                return Err(Refusal::Stale);
            };
            let leader = live
                .iter()
                .find(|s| s.target == link.target && s.exit.is_none() && !s.eof)
                .ok_or(Refusal::Stale)?;
            let current = gentrix_local::recovery_folder::leader(leader.pid)?;
            if current.path != folder.path
                || current.identity != folder.identity
                || current.machine != folder.machine
                || current.filesystem != folder.filesystem
            {
                return Err(Refusal::Stale);
            }
        }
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
            known(Transaction::HistoryLink(record, check))
        }
        Outcome::Refused(Refusal::Unsupported) => Err(Refusal::Unsupported),
        _ => Err(Refusal::Stale),
    }
}
