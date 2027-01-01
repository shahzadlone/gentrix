//! Personal organization follows a catalog ID, never a basename or a task.
//! Reading the catalog must still work when this optional record is busy.
use super::*;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

#[derive(Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Details {
    alias: String,
    pinned: bool,
    goal: String,
    tags: Vec<String>,
}

impl Details {
    fn valid(&self) -> bool {
        (self.alias.is_empty() || (self.alias.len() <= 80 && valid_title(&self.alias)))
            && (self.goal.is_empty() || valid_title(&self.goal))
            && self.tags.len() <= 8
            && self.tags.iter().enumerate().all(|(i, tag)| {
                tag.len() <= 32
                    && valid_title(tag)
                    && !tag.contains(',')
                    && !self.tags[..i].contains(tag)
            })
    }
}

#[derive(Default, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Book {
    revision: Option<OperationId>,
    v1: BTreeMap<ProjectId, Details>,
}

impl Book {
    fn open() -> Result<(private::Record, Self), Refusal> {
        let record = private::ORGANIZATION.try_open().map_err(|e| {
            if e.kind() == io::ErrorKind::WouldBlock {
                Refusal::Busy
            } else {
                Refusal::StorageBlocked
            }
        })?;
        let book: Self = record
            .read()
            .map_err(|_| Refusal::StorageBlocked)?
            .unwrap_or_default();
        if book.v1.len() > 64
            || (!book.v1.is_empty() && book.revision.is_none())
            || book
                .v1
                .values()
                .any(|d| !d.valid() || *d == Details::default())
        {
            return Err(Refusal::StorageBlocked);
        }
        Ok((record, book))
    }
}

pub(crate) fn list(client: &mut Client) -> io::Result<()> {
    #[derive(Serialize)]
    struct Report<'a> {
        instance: Instance,
        projects: Vec<Entry<'a>>,
        organization: Option<Book>,
    }
    let catalog = catalog(client)?;
    let mut projects: Vec<_> = catalog.iter().map(Entry::from).collect();
    let organization = Book::open().ok().map(|(_, mut book)| {
        book.v1.retain(|id, _| projects.iter().any(|p| p.id == *id));
        if !book.v1.is_empty() {
            projects.sort_by_key(|p| !book.v1.get(&p.id).is_some_and(|d| d.pinned));
        }
        book
    });
    print_private(&Report {
        instance: client.instance(),
        projects,
        organization,
    })
}

pub(crate) fn edit(client: &mut Client, id: &str, expected: &str) -> io::Result<()> {
    #[derive(Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Change {
        root: String,
        details: Details,
    }
    let id = id.parse().map_err(io::Error::other)?;
    let expected = if expected == "none" {
        None
    } else {
        Some(expected.parse().map_err(io::Error::other)?)
    };
    let change: Change = match bounded_request(32 << 10) {
        Ok(value) => value,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if !change.details.valid() {
        return print_outcome(Outcome::Refused(Refusal::Invalid));
    }
    // Do not hold the private lock across a service read. A repaired path
    // keeps its ID but must be reviewed before editing from an older list.
    if !catalog(client)?
        .iter()
        .any(|p| p.id == id && p.root == change.root)
    {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let (record, mut book) = match Book::open() {
        Ok(state) => state,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if book.revision != expected {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let changed = if change.details == Details::default() {
        book.v1.remove(&id).is_some()
    } else if book.v1.get(&id) == Some(&change.details) {
        false
    } else {
        if book.v1.len() >= 64 && !book.v1.contains_key(&id) {
            return print_outcome(Outcome::Refused(Refusal::Exhausted));
        }
        book.v1.insert(id, change.details);
        true
    };
    if changed {
        book.revision = Some(Client::operation_id()?);
        record.publish(&book)?;
    }
    drop(record);
    print_private(&serde_json::json!({"project":id, "revision":book.revision, "changed":changed}))
}
