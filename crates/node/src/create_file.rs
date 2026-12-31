//! File effects run outside the catalog writer. A pending reservation is not
//! replayable: a missing name may mean that somebody removed a created file.
use super::*;
use gentrix_local::project::files;
use sha2::{Digest, Sha256};

pub(super) fn definitive(reason: Refusal) -> bool {
    matches!(
        reason,
        Refusal::Conflict
            | Refusal::Invalid
            | Refusal::Denied
            | Refusal::Stale
            | Refusal::Exhausted
            | Refusal::Unsupported
            | Refusal::Offline
    )
}

pub(super) fn run(
    writer: &Writer,
    instance: Instance,
    request: Box<CreateFile>,
    review: Option<String>,
) -> Result<Outcome, Refusal> {
    if request.instance != instance {
        return Err(Refusal::Stale);
    }
    let operation = request.operation;
    let project = request.project;
    let mut action = Action::CreateFile { request, review };
    let binding = digest(&action);
    let Action::CreateFile { review, .. } = &mut action else {
        unreachable!()
    };
    let token = review.take();
    let draft_digest = if token.is_some() {
        digest(&action)
    } else {
        binding
    };
    let Action::CreateFile { request, .. } = action else {
        unreachable!()
    };
    let transact =
        |phase| writer.apply(Transaction::FileCreate(operation, binding, project, phase));
    let saved = match transact(NativePhase::Lookup)? {
        Decision::Known(known) => return Ok(known),
        Decision::FileScope(saved) => saved,
        _ => unreachable!(),
    };
    let check = || {
        let prepared = files::prepare(&saved, &request.draft)?;
        let mut hash = Sha256::new();
        hash.update(b"gentrix.v1.file-review\0");
        hash.update(draft_digest);
        hash.update(gentrix_local::project::fingerprint(&saved));
        hash.update(prepared.revision());
        let review = format!("{:x}", hash.finalize());
        if token.as_ref().is_some_and(|t| *t != review) {
            return Err(Refusal::Stale);
        }
        Ok((prepared, review))
    };
    let (prepared, review) = match check() {
        Ok(plan) => plan,
        Err(reason) if token.is_some() => {
            // A simultaneous identical submission may have published while
            // we checked the directory. Its receipt takes precedence.
            return match transact(NativePhase::Lookup)? {
                Decision::Known(known) => Ok(known),
                _ => Err(reason),
            };
        }
        Err(reason) => return Err(reason),
    };
    if token.is_none() {
        return match transact(NativePhase::Check)? {
            Decision::Known(Outcome::Unreserved { .. }) => Ok(Outcome::FileCreateReview {
                instance,
                operation,
                project,
                root: Some(saved.root),
                review,
            }),
            Decision::Known(known) => Ok(known),
            _ => unreachable!(),
        };
    }
    let intent = match transact(NativePhase::Reserve)? {
        Decision::Dispatch(intent) => intent,
        Decision::Known(known) => return Ok(known),
        _ => unreachable!(),
    };
    let result = match prepared.publish() {
        Ok(version) => Outcome::FileCreated(Box::new(FileCreated {
            instance,
            operation,
            project,
            binding,
            version,
        })),
        Err(reason) if definitive(reason) => Outcome::Refused(reason),
        Err(_) => return Err(Refusal::Unknown),
    };
    match writer
        .apply(Transaction::Publish(
            operation,
            intent,
            Box::new(result),
            None,
        ))
        .map_err(|_| Refusal::Unknown)?
    {
        Decision::Known(known) => Ok(known),
        _ => unreachable!(),
    }
}
