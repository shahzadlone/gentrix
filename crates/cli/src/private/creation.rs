//! Device-local directory creation. Reserve before touching the destination;
//! never hold the device lock across filesystem work or a keeper request.
use super::{Kind, Record};
use gentrix_client::Client;
use gentrix_protocol::{DirectoryIdentity, OperationId, Refusal, Revision};
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use serde_json::{Value, json};
use std::{collections::VecDeque, marker::PhantomData};

const KEEP: usize = 64;

#[derive(Serialize, Deserialize, PartialEq, Eq, Clone, Copy)]
#[serde(rename_all = "snake_case")]
pub(crate) enum State {
    Unknown,
    Failed,
    Published(DirectoryIdentity),
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Claim<W> {
    operation: OperationId,
    review: String,
    state: State,
    started: Option<Revision>,
    witness: Option<W>,
}

impl<W> Claim<W> {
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

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Book<W> {
    revision: OperationId,
    v1: VecDeque<Claim<W>>,
}

#[derive(Clone, Copy)]
pub(crate) struct Approval<'a> {
    pub operation: OperationId,
    pub previous: OperationId,
    pub review: &'a str,
}

pub(crate) struct Ledger<W>(Kind, PhantomData<W>);

impl<W: Serialize + DeserializeOwned> Ledger<W> {
    pub const fn new(kind: Kind) -> Self {
        Self(kind, PhantomData)
    }

    fn read(&self) -> Result<(Record, Option<Book<W>>), Refusal> {
        let file = self.0.open().map_err(|_| Refusal::StorageBlocked)?;
        let book = file
            .read::<Book<W>>()
            .map_err(|_| Refusal::StorageBlocked)?;
        if let Some(book) = &book {
            let mut operations = std::collections::BTreeSet::new();
            if book.v1.len() > KEEP || book.v1.iter().any(|c| !operations.insert(c.operation)) {
                return Err(Refusal::StorageBlocked);
            }
        }
        Ok((file, book))
    }

    pub fn revision(&self) -> Result<OperationId, Refusal> {
        let (file, book) = self.read()?;
        if let Some(book) = book {
            return Ok(book.revision);
        }
        let book = Book::<W> {
            revision: Client::operation_id().map_err(|_| Refusal::Offline)?,
            v1: VecDeque::new(),
        };
        file.publish(&book).map_err(|_| Refusal::StorageBlocked)?;
        Ok(book.revision)
    }

    fn lookup(&self, key: Approval<'_>, reserve: bool) -> Result<Option<State>, Refusal> {
        let (file, book) = self.read()?;
        let mut book = book.ok_or(Refusal::Unknown)?;
        if let Some(claim) = book.v1.iter().find(|c| c.operation == key.operation) {
            if claim.review != key.review {
                return Err(Refusal::Conflict);
            }
            return Ok(Some(claim.state));
        }
        if book.revision != key.previous {
            return Err(Refusal::Stale);
        }
        if reserve {
            // Rotate the absence fence when a missing claim may be an eviction.
            if book.v1.len() == KEEP {
                book.v1.pop_front();
                book.revision = Client::operation_id().map_err(|_| Refusal::Offline)?;
            }
            book.v1.push_back(Claim {
                operation: key.operation,
                review: key.review.to_owned(),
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

    fn update(
        &self,
        operation: OperationId,
        review: &str,
        change: impl FnOnce(&mut Claim<W>) -> Result<(), Refusal>,
    ) -> Result<(), Refusal> {
        let (file, book) = self.read()?;
        let mut book = book.ok_or(Refusal::Unknown)?;
        let claim = book
            .v1
            .iter_mut()
            .find(|c| c.operation == operation && c.review == review && c.state == State::Unknown)
            .ok_or(Refusal::Unknown)?;
        change(claim)?;
        file.publish(&book).map_err(|_| Refusal::StorageBlocked)
    }

    pub fn prepared(
        &self,
        operation: OperationId,
        review: &str,
        witness: W,
    ) -> Result<(), Refusal> {
        self.update(operation, review, |claim| {
            if claim.witness.is_some() {
                return Err(Refusal::Unknown);
            }
            claim.witness = Some(witness);
            Ok(())
        })
    }

    pub fn run<P>(
        &self,
        client: &mut Client,
        key: Approval<'_>,
        inspect: bool,
        plan: impl FnOnce(&mut Client) -> Result<P, Refusal>,
        publish: impl FnOnce(P, &mut Client) -> Result<DirectoryIdentity, Refusal>,
    ) -> Result<Option<State>, Refusal> {
        let prior = self.lookup(key, false)?;
        if prior.is_some() || inspect {
            return Ok(prior);
        }
        let ready = match plan(client) {
            Ok(plan) => plan,
            // A concurrent publisher may have won while checking the name.
            Err(reason) => return self.lookup(key, false)?.map(Some).ok_or(reason),
        };
        if let Some(state) = self.lookup(key, true)? {
            return Ok(Some(state));
        }
        let result = publish(ready, client);
        let state = match result {
            Ok(id) => State::Published(id),
            Err(Refusal::Unknown) => return Err(Refusal::Unknown),
            Err(_) => State::Failed,
        };
        self.update(key.operation, key.review, |claim| {
            claim.state = state;
            Ok(())
        })
        .map_err(|_| Refusal::Unknown)?;
        result.map(|_| Some(state))
    }

    pub fn history(&self) -> Result<Value, Refusal> {
        let (_, book) = self.read()?;
        let rows: Vec<_> = book.iter().flat_map(|b| b.v1.iter().rev()).map(|c| {
            json!({"operation":c.operation,"state":c.status(),"startedUnixMs":c.started,"checkable":c.checkable()})
        }).collect();
        Ok(json!({"present":book.is_some(), "receipts":rows}))
    }

    pub fn witness(&self, operation: OperationId) -> Result<(&'static str, W), Refusal> {
        let (_, book) = self.read()?;
        let claim = book
            .and_then(|b| b.v1.into_iter().find(|c| c.operation == operation))
            .ok_or(Refusal::Missing)?;
        if !claim.checkable() {
            return Err(Refusal::Unsupported);
        }
        Ok((claim.status(), claim.witness.ok_or(Refusal::Unsupported)?))
    }
}
