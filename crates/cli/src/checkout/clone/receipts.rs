use super::*;
use private::creation::Ledger;

pub(super) const LOG: Ledger<Witness> = Ledger::new(private::CLONES);

// A crash can occur after the no-replace rename and before the receipt.
// Persist the expected location, directory and Git identity first. Keep
// metadata private even in the log: no absolute path, branch or commit.
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Witness {
    destination: String,
    directory: DirectoryIdentity,
    checkout: String,
}

fn destination(operation: OperationId, root: &str) -> Result<String, Refusal> {
    hash(("gentrix.clone.destination.v1", operation, root))
}

fn checkout(operation: OperationId, copy: &Checkout) -> Result<String, Refusal> {
    hash((
        "gentrix.clone.checkout.v1",
        operation,
        copy.worktree.identity,
        &copy.branch,
        &copy.commit,
        &copy.object_format,
    ))
}

pub(super) fn prepared(
    request: &Request,
    directory: DirectoryIdentity,
    copy: &Checkout,
) -> Result<(), Refusal> {
    LOG.prepared(
        request.operation,
        &request.token()?,
        Witness {
            destination: destination(request.operation, &request.root)?,
            directory,
            checkout: checkout(request.operation, copy)?,
        },
    )
}

pub(super) fn verify(
    operation: &str,
    root: &str,
    client: Option<&mut Client>,
) -> Result<Value, Refusal> {
    let operation = operation
        .parse::<OperationId>()
        .map_err(|_| Refusal::Invalid)?;
    let (receipt, witness) = LOG.witness(operation)?;
    if destination(operation, root)? != witness.destination {
        return Err(Refusal::Stale);
    }
    let copy = inspect_directory(root, witness.directory)?.ok_or(Refusal::Stale)?;
    if copy.worktree != copy.common || checkout(operation, &copy)? != witness.checkout {
        return Err(Refusal::Stale);
    }
    let (mut review, identity) = project::review(root.to_owned())?;
    if identity != witness.directory || review.root != root {
        return Err(Refusal::Stale);
    }
    let offer = if let Some(client) = client {
        for entry in catalog(client)? {
            if entry.root == root || entry.identity == identity {
                if entry.root != root || entry.identity != identity {
                    return Err(Refusal::Conflict);
                }
                review.existing = Some(entry.id);
                break;
            }
        }
        Some(review)
    } else {
        None
    };
    Ok(
        json!({"operation":operation,"receipt":receipt,"root":root,"branch":copy.branch,
        "commit":copy.commit,"projectReview":offer}),
    )
}
