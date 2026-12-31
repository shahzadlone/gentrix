//! Private operation journal. Only a newly committed reservation authorizes
//! dispatch. A reservation without a receipt is unresolved, including on reopen.
//! The node supplies redacted intent and receipt JSON, never the launch request.

pub mod checkpoint;
mod defra;
mod directory;
pub mod footprint;
mod payload;

pub use defra::prepare_runtime;
use defra::{Node, Transaction};
use gentrix_protocol::{
    ObservedExit, ObservedLoss, OperationId, Outcome, OwnerLoss, ScopeOom, Target,
};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::HashSet;
use std::ffi::{CStr, CString};
use std::fs::File;
use std::io::{self, Error, ErrorKind};
use std::path::Path;

// Bound the whole v1 inventory, not just each request. Never evict retry keys
// or block publishing the final receipt for an already reserved operation.
pub const CAPACITY: usize = 1024;
pub const MAX_PAYLOAD: usize = 16 * 1024;
const SCHEMA: &CStr = c"type OperationV1 {
    operation: String @index
    ordinal: Int
    intent: String
    receipt: String
}";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Record {
    pub operation: String,
    pub intent: String,
    pub receipt: Option<String>,
    pub observation: Option<RunObservation>,
}

/// The original exit-only representation serializes identically. Owner
/// loss may instead be witnessed without an exit, even after EOF.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct RunObservation {
    pub target: Target,
    pub code: Option<i32>,
    pub drained: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub workload_oom: Option<ScopeOom>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub owner_loss: Option<OwnerLoss>,
}

impl RunObservation {
    fn valid(self) -> bool {
        (self.code.is_some() || self.owner_loss.is_some())
            && self.workload_oom.is_none_or(|e| self.code == Some(-libc::SIGKILL) && e.valid())
            && self.owner_loss.is_none_or(|loss| {
                !matches!((loss.last_contact_ms, loss.observed_ms), (Some(last), Some(at)) if last > at)
                    && loss.owner_oom.is_none_or(|e| e.valid() && loss.observed_ms.is_some_and(|at| e.observed_ms <= at))
            })
    }

    // Wait and the event feed may witness the same result in either order.
    pub fn merge(self, other: Self) -> Option<Self> {
        fn combine<T: Copy + Eq>(a: Option<T>, b: Option<T>) -> Option<Option<T>> {
            if a.is_some() && b.is_some() && a != b {
                return None;
            }
            Some(a.or(b))
        }
        if self.target != other.target {
            return None;
        }
        Some(Self {
            target: self.target,
            code: combine(self.code, other.code)?,
            drained: self.drained || other.drained,
            workload_oom: combine(self.workload_oom, other.workload_oom)?,
            owner_loss: combine(self.owner_loss, other.owner_loss)?,
        })
    }

    pub fn exit(self) -> Option<ObservedExit> {
        Some(ObservedExit {
            target: self.target,
            code: self.code?,
            drained: self.drained,
            workload_oom: self.workload_oom,
        })
    }

    pub fn loss(self) -> Option<ObservedLoss> {
        Some(ObservedLoss {
            target: self.target,
            drained: self.drained,
            owner_loss: self.owner_loss?,
        })
    }
}

pub struct Catalog {
    // Drop the native handle before releasing the exclusive directory lock.
    node: Node,
    _lock: File,
    // Cross-check filtered reads against the complete inventory. An index miss
    // for a known operation must never authorize a second dispatch.
    keys: HashSet<OperationId>,
}

impl Catalog {
    pub fn remaining(&self) -> usize {
        CAPACITY - self.keys.len()
    }

    pub fn contains(&self, operation: OperationId) -> bool {
        self.keys.contains(&operation)
    }

    /// A pending or failed operation is also evidence against first run.
    pub fn has_operations(&self) -> bool {
        !self.keys.is_empty()
    }

    /// Open a dedicated private directory. Never initialize over partial state.
    pub fn open(dir: &Path) -> io::Result<Self> {
        Self::open_checked(dir, |_| Ok(()))
    }

    /// Validate application-level records in the same bounded snapshot used
    /// to reconstruct the index, before admitting the first reservation.
    pub fn open_checked(
        dir: &Path,
        mut check: impl FnMut(Record) -> io::Result<()>,
    ) -> io::Result<Self> {
        let directory = directory::Directory::lock(dir)?;
        let mut node = Node::open(&directory.database()?)?;
        if directory.fresh {
            node.schema(SCHEMA)?;
        }
        let (rows, keys) = scan(&mut node)?;
        for row in rows {
            check(row.record()?)?;
        }
        if directory.fresh {
            directory.seal()?;
        }
        Ok(Self {
            node,
            _lock: directory.lock,
            keys,
        })
    }

    pub fn inspect(&mut self, operation: &str) -> io::Result<Option<Record>> {
        let id = key(operation)?;
        let tx = self.node.begin(true)?;
        let row = lookup(&tx, operation, self.keys.contains(&id))?;
        tx.rollback()?;
        row.map(Document::record).transpose()
    }

    /// Returns true only to the first successful caller. False means inspect
    /// the original operation, never dispatch again, even if no receipt exists.
    pub fn reserve(&mut self, operation: &str, intent: &str) -> io::Result<bool> {
        self.insert(operation, intent, "")
    }

    /// A catalog-only decision has no external dispatch window. Publish it
    /// with its operation in a single transaction, never as a pending launch.
    pub fn decide(&mut self, operation: &str, intent: &str, receipt: &str) -> io::Result<bool> {
        payload::validate(receipt)?;
        self.insert(operation, intent, receipt)
    }

    fn insert(&mut self, operation: &str, intent: &str, receipt: &str) -> io::Result<bool> {
        let id = key(operation)?;
        payload::validate(intent)?;
        let tx = self.node.begin(false)?;
        if let Some(row) = lookup(&tx, operation, self.keys.contains(&id))? {
            tx.rollback()?;
            same(&row.intent, intent)?;
            if !receipt.is_empty() {
                same(&row.receipt, receipt)?;
            }
            return Ok(false);
        }
        if self.keys.len() >= CAPACITY {
            return Err(Error::new(
                ErrorKind::StorageFull,
                "catalog operation capacity reached",
            ));
        }
        #[derive(Serialize)]
        struct Reservation<'a> {
            operation: &'a str,
            ordinal: usize,
            intent: &'a str,
            receipt: &'a str,
        }
        let ordinal = self.keys.len() + 1;
        let vars = variables(&Reservation {
            operation,
            ordinal,
            intent,
            receipt,
        })?;
        let rows: Rows = tx.request(c"mutation($operation: String!, $ordinal: Int!, $intent: String!, $receipt: String!) {
            add_OperationV1(input: {operation: $operation, ordinal: $ordinal, intent: $intent, receipt: $receipt}) {
                _docID operation ordinal intent receipt
            }
        }", Some(&vars))?;
        let saved = rows.one()?.ok_or_else(invalid_store)?;
        if saved.operation != operation
            || saved.ordinal != ordinal
            || saved.intent != intent
            || saved.receipt != receipt
        {
            return Err(invalid_store());
        }
        tx.commit()?;
        self.keys.insert(id);
        Ok(true)
    }

    /// The receipt includes the published binding/layout. One document change
    /// makes both visible, or neither. A different second result is a conflict.
    pub fn publish(&mut self, operation: &str, intent: &str, receipt: &str) -> io::Result<()> {
        let id = key(operation)?;
        payload::validate(intent)?;
        payload::validate(receipt)?;
        let tx = self.node.begin(false)?;
        let row = lookup(&tx, operation, self.keys.contains(&id))?
            .ok_or_else(|| Error::new(ErrorKind::NotFound, "operation not reserved"))?;
        same(&row.intent, intent)?;
        if !row.receipt.is_empty() {
            tx.rollback()?;
            return same(row.record()?.receipt.as_deref().unwrap(), receipt);
        }
        Self::commit_receipt(tx, row, receipt)
    }

    /// Append a fact to an exact published opening, not a second operation.
    /// The launch receipt returned by inspect and replay stays immutable.
    /// Exit, drain and owner evidence advance independently, never regress.
    pub fn observe(
        &mut self,
        operation: OperationId,
        mut observed: RunObservation,
    ) -> io::Result<()> {
        if !observed.valid() {
            return Err(invalid_store());
        }
        let tx = self.node.begin(false)?;
        let row = lookup(&tx, &operation.to_string(), self.keys.contains(&operation))?
            .ok_or_else(invalid_store)?;
        let opening = serde_json::to_string(&Outcome::Opened(observed.target))?;
        if let Some(old) = row.observation()? {
            observed = old.merge(observed).ok_or_else(invalid_store)?;
            if old == observed {
                return tx.rollback();
            }
        } else if row.receipt != opening {
            return Err(invalid_store());
        }
        let body = serde_json::to_string(&row.sealed(observed)?)?;
        payload::validate(&body)?;
        Self::commit_receipt(tx, row, &body)
    }

    fn commit_receipt(tx: Transaction<'_>, row: Document, receipt: &str) -> io::Result<()> {
        #[derive(Serialize)]
        struct Publication<'a> {
            id: &'a str,
            receipt: &'a str,
        }
        let vars = variables(&Publication {
            id: &row.id,
            receipt,
        })?;
        let rows: Rows = tx.request(
            c"mutation($id: String!, $receipt: String!) {
            update_OperationV1(docID: $id, input: {receipt: $receipt}) {
                _docID operation ordinal intent receipt
            }
        }",
            Some(&vars),
        )?;
        let saved = rows.one()?.ok_or_else(invalid_store)?;
        if saved.id != row.id
            || saved.operation != row.operation
            || saved.ordinal != row.ordinal
            || saved.intent != row.intent
            || saved.receipt != receipt
        {
            return Err(invalid_store());
        }
        tx.commit()
    }

    /// One snapshot in reservation order, including unresolved operations.
    pub fn records(&mut self) -> io::Result<Vec<Record>> {
        let (rows, keys) = scan(&mut self.node)?;
        if keys != self.keys {
            return Err(invalid_store());
        }
        rows.into_iter().map(Document::record).collect()
    }
}

fn key(operation: &str) -> io::Result<OperationId> {
    operation
        .parse()
        .map_err(|_| Error::new(ErrorKind::InvalidInput, "invalid operation ID"))
}

fn same(saved: &str, requested: &str) -> io::Result<()> {
    if saved != requested {
        return Err(Error::new(ErrorKind::AlreadyExists, "operation conflict"));
    }
    Ok(())
}

fn invalid_store() -> Error {
    Error::new(
        ErrorKind::InvalidData,
        "inconsistent catalog; recovery required",
    )
}

#[derive(Deserialize)]
struct Document {
    #[serde(rename = "_docID")]
    id: String,
    operation: String,
    ordinal: usize,
    intent: String,
    // Empty is an explicit pending sentinel. A missing field is corrupt, not pending.
    receipt: String,
}

// This envelope can only replace a canonical Opened(target). Older nodes
// reject it instead of silently dropping evidence of an exited process.
#[derive(Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct ObservationReceipt {
    #[serde(rename = "observed_exit")]
    observation: RunObservation,
    seal: [u8; 32],
}

impl Document {
    fn validate(&self) -> io::Result<OperationId> {
        if self.id.is_empty()
            || self.id.len() > 256
            || !(1..=CAPACITY).contains(&self.ordinal)
            || payload::validate(&self.intent).is_err()
            || (!self.receipt.is_empty() && payload::validate(&self.receipt).is_err())
        {
            return Err(invalid_store());
        }
        key(&self.operation).map_err(|_| invalid_store())
    }

    fn sealed(&self, observation: RunObservation) -> io::Result<ObservationReceipt> {
        let mut digest = Sha256::new();
        digest.update(b"gentrix.catalog.opened.exit.v1\0");
        serde_json::to_writer(&mut digest, &(&self.operation, &self.intent, observation))?;
        Ok(ObservationReceipt {
            observation,
            seal: digest.finalize().into(),
        })
    }

    fn observation(&self) -> io::Result<Option<RunObservation>> {
        if !self.receipt.starts_with(r#"{"observed_exit":"#) {
            return Ok(None);
        }
        let record: ObservationReceipt =
            gentrix_protocol::decode(self.receipt.as_bytes()).map_err(|_| invalid_store())?;
        if !record.observation.valid() || self.sealed(record.observation)? != record {
            return Err(invalid_store());
        }
        Ok(Some(record.observation))
    }

    fn record(self) -> io::Result<Record> {
        let observation = self.observation()?;
        let receipt = match observation {
            Some(fact) => Some(serde_json::to_string(&Outcome::Opened(fact.target))?),
            None => (!self.receipt.is_empty()).then_some(self.receipt),
        };
        Ok(Record {
            operation: self.operation,
            intent: self.intent,
            receipt,
            observation,
        })
    }
}

#[derive(Deserialize)]
struct Rows {
    #[serde(
        rename = "OperationV1",
        alias = "add_OperationV1",
        alias = "update_OperationV1"
    )]
    rows: Vec<Document>,
}

impl Rows {
    fn one(mut self) -> io::Result<Option<Document>> {
        if self.rows.len() > 1 {
            return Err(invalid_store());
        }
        let row = self.rows.pop();
        if let Some(doc) = &row {
            doc.validate()?;
        }
        Ok(row)
    }
}

fn variables(value: &impl Serialize) -> io::Result<CString> {
    // JSON escapes NUL bytes; neither caller data nor document IDs become query text.
    CString::new(serde_json::to_vec(value)?).map_err(|e| Error::new(ErrorKind::InvalidInput, e))
}

fn lookup(tx: &Transaction<'_>, operation: &str, expected: bool) -> io::Result<Option<Document>> {
    #[derive(Serialize)]
    struct Lookup<'a> {
        operation: &'a str,
    }
    let vars = variables(&Lookup { operation })?;
    let rows: Rows = tx.request(
        c"query($operation: String!) {
        OperationV1(filter: {operation: {_eq: $operation}}, limit: 2) {
            _docID operation ordinal intent receipt
        }
    }",
        Some(&vars),
    )?;
    let row = rows.one()?;
    if row.is_some() != expected || row.as_ref().is_some_and(|doc| doc.operation != operation) {
        return Err(invalid_store());
    }
    Ok(row)
}

fn scan(node: &mut Node) -> io::Result<(Vec<Document>, HashSet<OperationId>)> {
    let tx = node.begin(true)?;
    // Fetch one beyond CAPACITY; a truncated inventory must not look complete.
    let Rows { mut rows } = tx.request(
        c"{
        OperationV1(limit: 1025) { _docID operation ordinal intent receipt }
    }",
        None,
    )?;
    tx.rollback()?;
    if rows.len() > CAPACITY {
        return Err(invalid_store());
    }
    rows.sort_unstable_by_key(|doc| doc.ordinal);
    let mut seen = HashSet::with_capacity(rows.len());
    for (i, doc) in rows.iter().enumerate() {
        if doc.ordinal != i + 1 || !seen.insert(doc.validate()?) {
            return Err(invalid_store());
        }
    }
    Ok((rows, seen))
}
