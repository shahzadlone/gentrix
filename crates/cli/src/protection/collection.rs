//! Single-record encrypted collections. Keep the desktop directory lock only
//! during local record I/O, never while prompting, parsing or contacting a host.
use super::{Envelope, Protection, Purpose};
use crate::{Client, OperationId, Refusal, private};
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use std::io;

#[derive(Clone, Copy)]
pub(crate) enum Store {
    Programs,
    OmpLinks,
}

impl Store {
    fn location(self) -> (private::Kind, Purpose, &'static str) {
        match self {
            Self::Programs => (private::PROGRAMS, Purpose::Programs, "presets"),
            Self::OmpLinks => (private::OMP_LINKS, Purpose::OmpLinks, "links"),
        }
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Book<T> {
    revision: OperationId,
    entries: Vec<T>,
}

fn storage<T>(result: io::Result<T>) -> Result<T, Refusal> {
    result.map_err(|e| match e.kind() {
        io::ErrorKind::WouldBlock => Refusal::Busy,
        _ => Refusal::StorageBlocked,
    })
}

pub(crate) struct Collection<T> {
    store: Store,
    original: Option<Envelope>,
    protection: Option<Protection>,
    pub area: (u64, u64),
    pub revision: Option<OperationId>,
    pub entries: Vec<T>,
}

impl<T: Serialize + DeserializeOwned> Collection<T> {
    pub fn open(store: Store, max: usize) -> Result<Self, Refusal> {
        let (kind, purpose, slot) = store.location();
        let record = storage(kind.try_open())?;
        let area = storage(record.identity())?;
        let original = storage(record.read::<Envelope>())?;
        drop(record);
        let mut collection = Self {
            store,
            area,
            original,
            protection: None,
            revision: None,
            entries: Vec::new(),
        };
        if let Some(sealed) = &collection.original {
            let protection = Protection::lookup(purpose, sealed)?;
            let book: Book<T> = protection.open(slot, sealed)?;
            if book.entries.len() > max {
                return Err(Refusal::StorageBlocked);
            }
            collection.protection = Some(protection);
            collection.revision = Some(book.revision);
            collection.entries = book.entries;
            collection.current()?;
        }
        Ok(collection)
    }

    pub fn current(&self) -> Result<private::Record, Refusal> {
        let record = storage(self.store.location().0.try_open())?;
        if storage(record.identity())? != self.area
            || storage(record.read::<Envelope>())? != self.original
        {
            return Err(Refusal::Stale);
        }
        Ok(record)
    }

    pub fn commit(
        mut self,
        check_first: impl FnOnce(&[T]) -> Result<(), Refusal>,
    ) -> Result<OperationId, Refusal> {
        let revision = Client::operation_id().map_err(|_| Refusal::Offline)?;
        let (_, purpose, slot) = self.store.location();
        let protection = match self.protection.take() {
            Some(key) => key,
            None => {
                // Only the first reviewed publication creates a key. Repeat
                // the source checks across the interactive setup interval.
                let key = Protection::create(purpose)?;
                check_first(&self.entries)?;
                key
            }
        };
        let book = Book {
            revision,
            entries: std::mem::take(&mut self.entries),
        };
        let sealed = protection.seal(slot, &book)?;
        storage(self.current()?.publish(&sealed))?;
        Ok(revision)
    }
}
