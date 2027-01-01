//! Reserve before creating the stage. A lost writer leaves an unknown claim,
//! not an invitation to run it again. Never hold the device lock across Git.
use super::*;
use std::collections::VecDeque;

const KEEP: usize = 64;

#[derive(Serialize, Deserialize, PartialEq, Eq, Clone, Copy)]
#[serde(rename_all = "snake_case")]
pub(super) enum State {
    Unknown,
    Failed,
    Published(DirectoryIdentity),
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Claim {
    operation: OperationId,
    review: String,
    state: State,
    started: Option<Revision>,
    witness: Option<Witness>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Book {
    revision: OperationId,
    v1: VecDeque<Claim>,
}

fn read() -> Result<(private::Record, Option<Book>), Refusal> {
    let file =
        private::Record::open("project-clones", 48 << 10).map_err(|_| Refusal::StorageBlocked)?;
    let book = file.read::<Book>().map_err(|_| Refusal::StorageBlocked)?;
    if let Some(book) = &book {
        let mut operations = std::collections::BTreeSet::new();
        if book.v1.len() > KEEP || book.v1.iter().any(|c| !operations.insert(c.operation)) {
            return Err(Refusal::StorageBlocked);
        }
    }
    Ok((file, book))
}

fn open(initialize: bool) -> Result<(private::Record, Book), Refusal> {
    let (file, book) = read()?;
    let book = match book {
        Some(book) => book,
        None if initialize => {
            let book = Book {
                revision: Client::operation_id().map_err(|_| Refusal::Offline)?,
                v1: VecDeque::new(),
            };
            file.publish(&book).map_err(|_| Refusal::StorageBlocked)?;
            book
        }
        None => return Err(Refusal::Unknown),
    };
    Ok((file, book))
}

pub(super) fn revision() -> Result<OperationId, Refusal> {
    Ok(open(true)?.1.revision)
}

pub(super) fn lookup(
    request: &Request,
    review: &str,
    reserve: bool,
) -> Result<Option<State>, Refusal> {
    let (file, mut book) = open(false)?;
    if let Some(claim) = book.v1.iter().find(|c| c.operation == request.operation) {
        if claim.review != review {
            return Err(Refusal::Conflict);
        }
        return Ok(Some(claim.state));
    }
    if book.revision != request.previous {
        return Err(Refusal::Stale);
    }
    if reserve {
        // Rotate the absence fence on eviction. Unrelated reviews remain
        // usable until a missing claim might be an evicted receipt.
        if book.v1.len() == KEEP {
            book.v1.pop_front();
            book.revision = Client::operation_id().map_err(|_| Refusal::Offline)?;
        }
        book.v1.push_back(Claim {
            operation: request.operation,
            review: review.to_owned(),
            state: State::Unknown,
            started: std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .ok()
                .and_then(|d| u64::try_from(d.as_millis()).ok())
                .map(Revision),
            witness: None,
        });
        file.publish(&book).map_err(|_| Refusal::Unknown)?;
    }
    Ok(None)
}

// A crash can occur after the no-replace rename and before the receipt.
// Persist the expected location, directory and Git identity first. Keep
// metadata private even in the log: no absolute path, branch or commit.
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Witness {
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
    let review = request.token()?;
    let (file, mut book) = open(false)?;
    let claim = book
        .v1
        .iter_mut()
        .find(|c| {
            c.operation == request.operation
                && c.review == review
                && c.state == State::Unknown
                && c.witness.is_none()
        })
        .ok_or(Refusal::Unknown)?;
    claim.witness = Some(Witness {
        destination: destination(request.operation, &request.root)?,
        directory,
        checkout: checkout(request.operation, copy)?,
    });
    file.publish(&book).map_err(|_| Refusal::StorageBlocked)
}

impl Claim {
    fn status(&self) -> &'static str {
        match self.state {
            State::Published(_) => "published",
            State::Failed => "failed",
            State::Unknown => "unknown",
        }
    }

    fn checkable(&self) -> bool {
        self.witness.is_some() && self.state != State::Failed
    }
}

pub(super) fn history() -> Result<Value, Refusal> {
    let (_, book) = read()?;
    let rows: Vec<_> = book.iter().flat_map(|b| b.v1.iter().rev()).map(|c| {
        json!({"operation":c.operation,"state":c.status(),"startedUnixMs":c.started,"checkable":c.checkable()})
    }).collect();
    Ok(json!({"present":book.is_some(), "receipts":rows}))
}

pub(super) fn verify(
    operation: &str,
    root: &str,
    client: Option<&mut Client>,
) -> Result<Value, Refusal> {
    let operation = operation
        .parse::<OperationId>()
        .map_err(|_| Refusal::Invalid)?;
    let (_, book) = read()?;
    let claim = book
        .as_ref()
        .and_then(|b| b.v1.iter().find(|c| c.operation == operation))
        .ok_or(Refusal::Missing)?;
    let witness = claim
        .witness
        .as_ref()
        .filter(|_| claim.checkable())
        .ok_or(Refusal::Unsupported)?;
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
        json!({"operation":operation,"receipt":claim.status(),"root":root,"branch":copy.branch,
        "commit":copy.commit,"projectReview":offer}),
    )
}

pub(super) fn finish(request: &Request, review: &str, state: State) -> Result<(), Refusal> {
    let (file, mut book) = open(false).map_err(|_| Refusal::Unknown)?;
    let claim = book
        .v1
        .iter_mut()
        .find(|c| {
            c.operation == request.operation && c.review == review && c.state == State::Unknown
        })
        .ok_or(Refusal::Unknown)?;
    claim.state = state;
    file.publish(&book).map_err(|_| Refusal::Unknown)
}
