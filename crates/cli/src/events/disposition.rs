//! Manual task disposition is local to the device and the original keeper.
//! It is not a program outcome, an automatic settlement rule or a command
//! to a provider. Never carry a label to a new occupant of the same pane.
use super::*;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

#[derive(Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum State {
    Active,
    Settled,
    Archived,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Mark {
    target: Target,
    state: State,
}

#[derive(Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Book {
    revision: Option<OperationId>,
    v1: BTreeMap<TaskId, Mark>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Change {
    task: TaskId,
    target: Target,
    state: State,
}

impl Book {
    fn open(instance: Instance) -> Result<(private::Record, Self), Refusal> {
        let file = private::DISPOSITION.try_open().map_err(|err| {
            if err.kind() == io::ErrorKind::WouldBlock {
                Refusal::Busy
            } else {
                Refusal::StorageBlocked
            }
        })?;
        let mut book: Self = file
            .read()
            .map_err(|_| Refusal::StorageBlocked)?
            .unwrap_or_default();
        if book.v1.len() > 128
            || (book.revision.is_none() && !book.v1.is_empty())
            || book.v1.values().any(|mark| mark.state == State::Active)
        {
            return Err(Refusal::StorageBlocked);
        }
        // The file's revision still fences a lagging window across a cold
        // restart. No rows from a different keeper enter the new desk.
        book.v1.retain(|_, mark| mark.target.instance == instance);
        Ok((file, book))
    }
}

pub(super) fn project(snapshot: &Observation) -> Option<Book> {
    let (_, mut book) = Book::open(snapshot.layout.instance).ok()?;
    book.v1.retain(|task, mark| {
        snapshot
            .layout
            .tasks
            .iter()
            .any(|t| t.task == *task && t.run == mark.target.run)
            && snapshot.programs.iter().any(|p| p.target == mark.target)
    });
    Some(book)
}

pub(crate) fn change(client: &mut Client, expected: &str) -> io::Result<()> {
    let change: Change = match bounded_request(4096) {
        Ok(value) => value,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    let revision = match expected {
        "none" => None,
        value => Some(value.parse().map_err(io::Error::other)?),
    };
    let cut = observe(client, None)?;
    let Some(program) = cut.programs.iter().find(|p| p.target == change.target) else {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    };
    if change.target.instance != client.instance()
        || !cut
            .layout
            .tasks
            .iter()
            .any(|t| t.task == change.task && t.run == change.target.run)
    {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    if change.state != State::Active
        && (program.exit.is_none() || !program.eof || program.owner_loss.is_some())
    {
        return print_outcome(Outcome::Refused(Refusal::Denied));
    }
    let (file, mut book) = match Book::open(client.instance()) {
        Ok(book) => book,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if revision != book.revision
        || book
            .v1
            .get(&change.task)
            .is_some_and(|m| m.target != change.target)
    {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let previous = book.v1.get(&change.task).map_or(State::Active, |m| m.state);
    if previous != change.state {
        if change.state == State::Active {
            book.v1.remove(&change.task);
        } else {
            if book.v1.len() >= 128 && !book.v1.contains_key(&change.task) {
                return print_outcome(Outcome::Refused(Refusal::Exhausted));
            }
            book.v1.insert(
                change.task,
                Mark {
                    target: change.target,
                    state: change.state,
                },
            );
        }
        book.revision = Some(Client::operation_id()?);
        file.publish(&book)?;
    }
    print_private(&serde_json::json!({
        "revision": book.revision, "task": change.task, "target": change.target,
        "previous": previous, "state": change.state,
    }))
}
