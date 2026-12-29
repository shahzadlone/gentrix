//! Directory observation is outside the writer. Only a catalog decision can
//! establish membership, and adoption never dispatches a keeper operation.
use super::*;
use gentrix_local::{nonce, project};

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

pub(super) fn adopt(
    storage: &mut admission::Storage,
    instance: Instance,
    operation: OperationId,
    digest: [u8; 32],
    candidate: Result<Project, Refusal>,
) -> io::Result<Decision> {
    let key = operation.to_string();
    if let Some(record) = storage.db.inspect(&key)? {
        let intent: Intent =
            decode(record.intent.as_bytes()).map_err(|_| io::ErrorKind::InvalidData)?;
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
        version: VERSION,
        instance,
        digest,
        transfer: false,
        adoption: Some(project::fingerprint(&project)),
        rescue: None,
    };
    let outcome = Outcome::Adopted(project.clone());
    if !storage.db.decide(
        &key,
        &serde_json::to_string(&intent)?,
        &serde_json::to_string(&outcome)?,
    )? {
        return Err(io::ErrorKind::InvalidData.into());
    }
    storage.projects.push(project);
    Ok(Decision::Known(outcome))
}
