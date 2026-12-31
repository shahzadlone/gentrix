//! Directory observation is outside the writer. Only a catalog decision can
//! establish membership, and adoption never dispatches a keeper operation.
use super::*;
use gentrix_local::{nonce, project};
use std::collections::HashMap;

const LIMIT: usize = 64;

pub(super) fn candidate(path: String, token: &str) -> Result<Project, Refusal> {
    let (review, identity) = project::review(path).map_err(|_| Refusal::Stale)?;
    if review.review != token {
        return Err(Refusal::Stale);
    }
    Ok(Project {
        id: ProjectId::new(nonce().map_err(|_| Refusal::Offline)?).unwrap(),
        root: review.root,
        identity,
    })
}

pub(super) fn existing(
    projects: &[Project],
    root: &str,
    identity: DirectoryIdentity,
) -> Option<ProjectId> {
    projects
        .iter()
        .find(|p| p.root == root || p.identity == identity)
        .map(|p| p.id)
}

pub(super) fn check(projects: &[Project], project: &Project) -> Result<(), Refusal> {
    if !project::valid_record(project) {
        return Err(Refusal::Invalid);
    }
    if existing(projects, &project.root, project.identity).is_some()
        || projects.iter().any(|p| p.id == project.id)
    {
        return Err(Refusal::Conflict);
    }
    if projects.len() >= LIMIT {
        return Err(Refusal::Exhausted);
    }
    Ok(())
}

// The old name may be occupied by a different directory. Never modify it or
// infer a move from its absence. The new canonical name must pin the original.
pub(super) fn observe_move(change: &ProjectRelocation) -> Result<(), Refusal> {
    if !project::valid_relocation(change) {
        return Err(Refusal::Invalid);
    }
    match project::pin(&change.project) {
        Err(Refusal::Missing | Refusal::Stale | Refusal::Invalid) => (),
        Ok(_) => return Err(Refusal::Conflict),
        Err(reason) => return Err(reason),
    }
    project::pin_directory(&change.root, change.project.identity).map(|_| ())
}

// Used both for live decisions and while folding receipts in ordinal order.
pub(super) fn move_index(
    projects: &[Project],
    heads: &HashMap<ProjectId, OperationId>,
    change: &ProjectRelocation,
) -> Result<usize, Refusal> {
    if heads.get(&change.project.id) != Some(&change.previous) {
        return Err(Refusal::Stale);
    }
    let index = projects
        .iter()
        .position(|p| *p == change.project)
        .ok_or(Refusal::Stale)?;
    if projects.iter().any(|p| p.root == change.root) {
        return Err(Refusal::Conflict);
    }
    Ok(index)
}

pub(super) fn review_move(
    storage: &admission::Storage,
    instance: Instance,
    operation: OperationId,
    id: ProjectId,
    root: String,
) -> Result<Outcome, Refusal> {
    if storage.db.contains(operation) {
        return Err(Refusal::Conflict);
    }
    if journal::limits(storage.db.remaining()).ordinary_remaining == 0 {
        return Err(Refusal::Exhausted);
    }
    let project = storage
        .projects
        .iter()
        .find(|p| p.id == id)
        .ok_or(Refusal::Missing)?;
    let change = Box::new(ProjectRelocation {
        instance,
        operation,
        previous: storage.project_heads[&id],
        project: project.clone(),
        root,
    });
    move_index(&storage.projects, &storage.project_heads, &change)?;
    let review = Outcome::RelocationReview(change);
    // The review and receipt tags have equal encoded length. Two valid
    // individual paths can exceed the catalog limit after JSON escaping.
    if serde_json::to_vec(&review).unwrap().len() > gentrix_catalog::MAX_PAYLOAD {
        return Err(Refusal::Exhausted);
    }
    Ok(review)
}

pub(super) fn relocate(
    storage: &mut admission::Storage,
    instance: Instance,
    change: Box<ProjectRelocation>,
    observed: Result<(), Refusal>,
) -> io::Result<Decision> {
    let operation = change.operation;
    let intent = Intent {
        relocation: true,
        ..Intent::new(instance, project::relocation_binding(&change))
    };
    if change.instance != instance {
        return Ok(Decision::Known(Outcome::Refused(Refusal::Stale)));
    }
    if storage.db.contains(operation) {
        return lookup(&mut storage.db, instance, operation, Some(&intent));
    }
    let index = match observed
        .and_then(|()| move_index(&storage.projects, &storage.project_heads, &change))
    {
        Ok(index) => index,
        Err(reason) => return Ok(Decision::Known(Outcome::Refused(reason))),
    };
    if journal::limits(storage.db.remaining()).ordinary_remaining == 0 {
        return Ok(Decision::Known(Outcome::Refused(Refusal::Exhausted)));
    }
    let outcome = Outcome::ProjectRelocated(change);
    let receipt = serde_json::to_string(&outcome)?;
    if receipt.len() > gentrix_catalog::MAX_PAYLOAD {
        return Ok(Decision::Known(Outcome::Refused(Refusal::Exhausted)));
    }
    storage.snapshot()?;
    if !storage.db.decide(
        &operation.to_string(),
        &serde_json::to_string(&intent)?,
        &receipt,
    )? {
        return Err(io::ErrorKind::InvalidData.into());
    }
    let Outcome::ProjectRelocated(change) = &outcome else {
        unreachable!()
    };
    storage.project_heads.insert(change.project.id, operation);
    storage.projects[index].root.clone_from(&change.root);
    Ok(Decision::Known(outcome))
}

pub(super) fn adopt(
    storage: &mut admission::Storage,
    instance: Instance,
    operation: OperationId,
    digest: [u8; 32],
    candidate: Result<Project, Refusal>,
) -> io::Result<Decision> {
    let key = operation.to_string();
    if let Some(record) = storage.db.inspect(&key)? {
        let intent = Intent::parse(&record.intent)?;
        if intent.digest != digest || intent.adoption.is_none() {
            return Ok(Decision::Known(Outcome::Refused(Refusal::Conflict)));
        }
        let receipt = record.receipt.ok_or(io::ErrorKind::InvalidData)?;
        return Ok(Decision::Known(decode_receipt(
            &receipt, &intent, operation,
        )?));
    }
    if journal::limits(storage.db.remaining()).ordinary_remaining == 0 {
        return Ok(Decision::Known(Outcome::Refused(Refusal::Exhausted)));
    }
    let project = match candidate.and_then(|p| check(&storage.projects, &p).map(|_| p)) {
        Ok(p) => p,
        Err(reason) => return Ok(Decision::Known(Outcome::Refused(reason))),
    };
    storage.snapshot()?;
    let intent = Intent {
        adoption: Some(project::fingerprint(&project)),
        ..Intent::new(instance, digest)
    };
    let outcome = Outcome::Adopted(project.clone());
    if !storage.db.decide(
        &key,
        &serde_json::to_string(&intent)?,
        &serde_json::to_string(&outcome)?,
    )? {
        return Err(io::ErrorKind::InvalidData.into());
    }
    storage.project_heads.insert(project.id, operation);
    storage.projects.push(project);
    Ok(Decision::Known(outcome))
}
