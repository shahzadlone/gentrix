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
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Book {
    revision: OperationId,
    v1: VecDeque<Claim>,
}

fn open(initialize: bool) -> Result<(private::Record, Book), Refusal> {
    let file =
        private::Record::open("project-clones", 48 << 10).map_err(|_| Refusal::StorageBlocked)?;
    let book = match file.read::<Book>().map_err(|_| Refusal::StorageBlocked)? {
        Some(book) if book.v1.len() <= KEEP => book,
        None if initialize => {
            let book = Book {
                revision: Client::operation_id().map_err(|_| Refusal::Offline)?,
                v1: VecDeque::new(),
            };
            file.publish(&book).map_err(|_| Refusal::StorageBlocked)?;
            book
        }
        None => return Err(Refusal::Unknown),
        _ => return Err(Refusal::StorageBlocked),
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
        });
        file.publish(&book).map_err(|_| Refusal::Unknown)?;
    }
    Ok(None)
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
