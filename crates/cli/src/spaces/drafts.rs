//! Local history of fresh submissions, not a queue. Neither the name nor a
//! missing receipt can authorize a create, launch, or retry.
use super::*;
use gentrix_core::layout::MAX_SPACE_NAME_BYTES;
use serde::{Deserialize, Serialize};
use std::collections::{HashSet, VecDeque};

const LIMIT: usize = 64;

#[derive(Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum State {
    Unknown,
    StartupChanged,
    Refused,
    Created,
    ShellUnknown,
    ShellNotStarted,
    Started,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Entry {
    instance: Instance,
    operation: OperationId,
    name: String,
    mode: String,
    startup_operation: Option<OperationId>,
    space: Option<SpaceId>,
    target: Option<Target>,
    state: State,
    reason: Option<Refusal>,
}

fn valid_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= MAX_SPACE_NAME_BYTES
        && name.trim() == name
        && !name.chars().any(char::is_control)
}

impl Entry {
    fn valid(&self) -> bool {
        let shell = self.mode == "shell" && self.state != State::StartupChanged;
        valid_name(&self.name)
            && matches!(
                self.mode.as_str(),
                "empty" | "shell" | "unavailable" | "rejected"
            )
            && self.startup_operation.is_some() == shell
            && match (self.state, self.space, self.target, self.reason) {
                (State::Created, Some(_), None, None) => !shell,
                (State::Started, Some(_), Some(t), None) => shell && t.instance == self.instance,
                (State::StartupChanged, None, None, None)
                | (State::Unknown, None, None, Some(Refusal::Unknown)) => true,
                (State::ShellUnknown, Some(_), None, Some(Refusal::Unknown)) => shell,
                (State::Refused, None, None, Some(r)) => r != Refusal::Unknown,
                (State::ShellNotStarted, Some(_), None, Some(r)) => shell && r != Refusal::Unknown,
                _ => false,
            }
    }

    fn failed(&mut self, reason: Refusal) {
        self.reason = Some(reason);
        self.state = match (self.space, reason) {
            (None, Refusal::Unknown) => State::Unknown,
            (None, _) => State::Refused,
            (Some(_), Refusal::Unknown) => State::ShellUnknown,
            (Some(_), _) => State::ShellNotStarted,
        };
    }

    fn confirmed(&mut self, space: SpaceId, target: Option<Target>) {
        self.space = Some(space);
        self.target = target;
        self.reason = None;
        self.state = if target.is_some() {
            State::Started
        } else {
            State::Created
        };
    }

    fn check(&mut self, client: &mut Client) -> Result<(), Refusal> {
        if self.instance != client.instance() {
            return Err(Refusal::Stale);
        }
        if self.state == State::StartupChanged {
            return Ok(());
        }
        if !client.supports("operation.receipt") {
            return Err(Refusal::Unsupported);
        }
        let (space, revision) = match receipt(client, self.operation)? {
            Some(Outcome::CreatedSpace(created))
                if created.instance == self.instance
                    && self.space.is_none_or(|space| space == created.space)
                    && self.state != State::Refused =>
            {
                (created.space, Some(created.revision))
            }
            Some(Outcome::RecordedRefusal(reason)) if self.space.is_none() => {
                self.failed(reason);
                return Ok(());
            }
            None => match self.space {
                Some(space) => (space, None),
                None => return Ok(()),
            },
            _ => return Err(Refusal::Stale),
        };
        // A space may have been renamed; another space can now have this name.
        let layout = match client
            .request(Action::Tabs {})
            .map_err(|_| Refusal::Offline)?
        {
            Outcome::Tabs { layout, .. } => layout,
            Outcome::Refused(reason) => return Err(reason),
            _ => return Err(Refusal::Unknown),
        };
        if layout.instance != self.instance
            || revision.is_some_and(|r| layout.revision < r)
            || !layout.spaces.iter().any(|s| s.id == space)
        {
            return Err(Refusal::Stale);
        }
        let Some(operation) = self.startup_operation else {
            self.confirmed(space, None);
            return Ok(());
        };
        self.space = Some(space);
        match receipt(client, operation)? {
            Some(Outcome::Opened(target))
                if target.instance == self.instance && self.target.is_none_or(|t| t == target) =>
            {
                self.confirmed(space, Some(target));
            }
            Some(Outcome::RecordedRefusal(reason)) if self.target.is_none() => self.failed(reason),
            None if self.state == State::Unknown => self.failed(Refusal::Unknown),
            None => (),
            _ => return Err(Refusal::Stale),
        }
        Ok(())
    }
}

// A refusal of this read is not a recorded refusal of the mutation. In
// particular, an absent reservation may still be in flight on another socket.
fn receipt(client: &mut Client, operation: OperationId) -> Result<Option<Outcome>, Refusal> {
    match client
        .request(Action::Receipt { operation })
        .map_err(|_| Refusal::Offline)?
    {
        Outcome::Unpublished {} | Outcome::Refused(Refusal::Missing) => Ok(None),
        Outcome::Refused(reason) => Err(reason),
        outcome => Ok(Some(outcome)),
    }
}

#[derive(Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Book {
    v1: VecDeque<Entry>,
}

impl Book {
    fn open() -> Result<(private::Record, Self), Refusal> {
        let file = private::SPACE_DRAFTS
            .open()
            .map_err(|_| Refusal::StorageBlocked)?;
        let book = file
            .read::<Self>()
            .map_err(|_| Refusal::StorageBlocked)?
            .unwrap_or_default();
        let mut seen = HashSet::new();
        if book.v1.len() > LIMIT
            || book.v1.iter().any(|entry| {
                !entry.valid()
                    || !seen.insert(entry.operation)
                    || entry.startup_operation.is_some_and(|op| !seen.insert(op))
            })
        {
            return Err(Refusal::StorageBlocked);
        }
        Ok((file, book))
    }

    fn reserve(entry: Entry) -> Result<Entry, Refusal> {
        let (file, mut book) = Self::open()?;
        if book.v1.len() == LIMIT {
            let oldest = book
                .v1
                .iter()
                .rposition(|e| matches!(e.state, State::Created | State::Started))
                .ok_or(Refusal::Exhausted)?;
            book.v1.remove(oldest);
        }
        book.v1.push_front(entry);
        file.publish(&book).map_err(|_| Refusal::StorageBlocked)?;
        Ok(book.v1.pop_front().unwrap())
    }

    // Reopen after RPCs. Never restore a dismissal, reorder the history, or
    // let an older observation overwrite a more conclusive one.
    fn update(entry: &mut Entry) -> Result<(), Refusal> {
        let (file, mut book) = Self::open()?;
        let Some(saved) = book
            .v1
            .iter_mut()
            .find(|e| e.operation == entry.operation && e.instance == entry.instance)
        else {
            return Ok(());
        };
        let advance = match saved.state {
            State::Unknown => entry.state != State::Unknown,
            State::ShellUnknown => matches!(entry.state, State::ShellNotStarted | State::Started),
            State::ShellNotStarted => entry.state == State::Started,
            _ => false,
        };
        if !advance {
            std::mem::swap(entry, saved);
            return Ok(());
        }
        saved.state = entry.state;
        saved.reason = entry.reason;
        saved.space = entry.space;
        saved.target = entry.target;
        file.publish(&book).map_err(|_| Refusal::StorageBlocked)
    }
}

fn send(client: &mut Client, review: &str) -> Result<Entry, Refusal> {
    if review.len() != 64
        || !review
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
    {
        return Err(Refusal::Invalid);
    }
    let mut name = String::with_capacity(MAX_SPACE_NAME_BYTES + 1);
    io::stdin()
        .take((MAX_SPACE_NAME_BYTES + 1) as u64)
        .read_to_string(&mut name)
        .map_err(|_| Refusal::Invalid)?;
    if !valid_name(&name) {
        return Err(Refusal::Invalid);
    }
    let instance = client.instance();
    let (mut plan, launch) = startup(instance).map_err(|_| Refusal::Offline)?;
    let changed = plan["review"] != review;
    let Value::String(mode) = plan["mode"].take() else {
        return Err(Refusal::Invalid);
    };
    let operation = Client::operation_id().map_err(|_| Refusal::Offline)?;
    let mut entry = Book::reserve(Entry {
        instance,
        operation,
        name,
        mode,
        startup_operation: launch
            .as_ref()
            .filter(|_| !changed)
            .map(|(l, _)| l.operation),
        space: None,
        target: None,
        state: if changed {
            State::StartupChanged
        } else {
            State::Unknown
        },
        reason: (!changed).then_some(Refusal::Unknown),
    })?;
    if changed {
        return Ok(entry);
    }
    match create_reviewed(
        client,
        operation,
        &entry.name,
        launch,
        reminders::Startup::Announce,
    ) {
        Err(error) => entry.failed(error.reason()),
        Ok(Created { space, startup }) => match startup {
            None => entry.confirmed(space, None),
            Some((_, Ok(target))) => entry.confirmed(space, Some(target)),
            Some((_, Err(error))) => {
                entry.space = Some(space);
                entry.failed(error.reason());
            }
        },
    }
    if Book::update(&mut entry).is_err() {
        // The initial receipt addresses were synced before dispatch. A later
        // storage failure cannot turn a submitted operation into a safe retry.
        let _ = writeln!(
            io::stderr(),
            "Cannot update private space history; check operation {operation}."
        );
    }
    Ok(entry)
}

fn check(client: &mut Client, operation: &str) -> Result<Entry, Refusal> {
    let operation: OperationId = operation.parse().map_err(|_| Refusal::Invalid)?;
    let (_, book) = Book::open()?;
    let mut entry = book
        .v1
        .into_iter()
        .find(|e| e.operation == operation)
        .ok_or(Refusal::Missing)?;
    let previous = entry.state;
    entry.check(client)?;
    if entry.state != previous {
        Book::update(&mut entry)?;
    }
    Ok(entry)
}

fn finish<T: Serialize>(result: Result<T, Refusal>) -> io::Result<()> {
    match result {
        Ok(value) => print_private(&value),
        Err(reason) => print_outcome(Outcome::Refused(reason)),
    }
}

pub(crate) fn submit(client: &mut Client, review: &str) -> io::Result<()> {
    finish(send(client, review))
}

pub(crate) fn check_draft(client: &mut Client, operation: &str) -> io::Result<()> {
    finish(check(client, operation))
}

fn dismiss(id: &str) -> Result<Value, Refusal> {
    let operation: OperationId = id.parse().map_err(|_| Refusal::Invalid)?;
    let (file, mut book) = Book::open()?;
    let index = book
        .v1
        .iter()
        .position(|e| e.operation == operation)
        .ok_or(Refusal::Missing)?;
    book.v1.remove(index);
    file.publish(&book).map_err(|_| Refusal::StorageBlocked)?;
    Ok(json!({"dismissed":operation}))
}

pub(crate) fn local(args: &[String]) -> io::Result<()> {
    #[derive(Serialize)]
    struct History {
        entries: VecDeque<Entry>,
    }
    match args {
        [] => finish(Book::open().map(|(_, book)| History { entries: book.v1 })),
        [cmd, id] if cmd == "dismiss" => finish(dismiss(id)),
        _ => print_outcome(Outcome::Refused(Refusal::Invalid)),
    }
}
