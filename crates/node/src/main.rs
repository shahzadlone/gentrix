//! Layout effects use the catalog writer. An attached view uses its own
//! keeper stream and cannot be queued behind a database write.
use gentrix_catalog::{Catalog, RunObservation, checkpoint::Store};
use gentrix_local::{Channel, Listener, Peer, Service, digest, private_dir};
use gentrix_protocol::*;
use serde::{Deserialize, Serialize};
use std::{
    env, io,
    path::PathBuf,
    sync::{Arc, Mutex, OnceLock, mpsc},
    thread,
    time::Duration,
};
mod admission;
mod create_file;
mod earlier;
mod exits;
mod gents;
mod history_link;
mod journal;
mod projects;
mod retirement;

#[derive(Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Intent {
    version: u16,
    instance: Instance,
    digest: [u8; 32],
    // A digest alone cannot distinguish a substituted single-tab success
    // whose receipt lacks enough fields to reconstruct the original action.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    transfer: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    promote: bool,
    // The request digest covers the private name. Receipts and events
    // identify the target and revision without repeating that name.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    rename: Option<(SpaceId, Revision)>,
    // Older readers deny unknown fields, so even a pending reorder cannot
    // be mistaken for a keeper operation after a rollback.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    gents_reorder: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    history_link: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    relocation: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    file_create: Option<ProjectId>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    adoption: Option<[u8; 32]>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    rescue: Option<journal::Rescue>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    retirement: Option<retirement::Scope>,
}

impl Intent {
    fn new(instance: Instance, digest: [u8; 32]) -> Self {
        Self {
            version: VERSION,
            instance,
            digest,
            transfer: false,
            promote: false,
            rename: None,
            gents_reorder: false,
            history_link: false,
            relocation: false,
            file_create: None,
            adoption: None,
            rescue: None,
            retirement: None,
        }
    }

    fn parse(json: &str) -> io::Result<Self> {
        let intent: Self = decode(json.as_bytes()).map_err(|_| io::ErrorKind::InvalidData)?;
        let markers = [
            intent.transfer,
            intent.promote,
            intent.rename.is_some(),
            intent.gents_reorder,
            intent.history_link,
            intent.relocation,
            intent.file_create.is_some(),
            intent.adoption.is_some(),
            intent.rescue.is_some(),
            intent.retirement.is_some(),
        ];
        if intent.version != VERSION || markers.into_iter().filter(|&set| set).count() > 1 {
            return Err(io::ErrorKind::InvalidData.into());
        }
        Ok(intent)
    }

    fn for_keeper(&self) -> bool {
        !self.gents_reorder
            && !self.history_link
            && !self.relocation
            && self.adoption.is_none()
            && self.file_create.is_none()
    }
}

enum NativePhase {
    Lookup,
    Check,
    Reserve,
}

enum Transaction {
    Reserve {
        operation: OperationId,
        digest: [u8; 32],
        transfer: bool,
        promote: bool,
        rename: Option<(SpaceId, Revision)>,
        initial: bool,
        check_only: bool,
        project: Option<(ProjectId, [u8; 32])>,
        edit: Option<Edit>,
    },
    Native(OperationId, [u8; 32], NativePhase),
    HistoryLookup(OperationId, [u8; 32]),
    HistoryLink(history_link::Link, bool),
    Linked(TaskId, Target, history_link::Kind),
    References(TaskId, Target, Option<ProjectId>),
    Origin(Box<GentsOrigin>),
    SessionLinks(Box<GentsScope>),
    FileCreate(OperationId, [u8; 32], ProjectId, NativePhase),
    Journal,
    Pending,
    Receipt(OperationId),
    Adopt(OperationId, [u8; 32], Result<Project, Refusal>),
    Review(Box<ProjectReview>, DirectoryIdentity),
    ReviewRelocation(OperationId, ProjectId, String),
    Relocate(Box<ProjectRelocation>, Result<(), Refusal>),
    Projects,
    Inspect(OperationId),
    Saved,
    Interrupted(InterruptedKey),
    EarlierLayouts,
    EarlierLayout(Revision, Instance),
    EarlierEvidence(InterruptedKey),
    FindRecovery(earlier::Lookup),
    Publish(OperationId, String, Box<Outcome>, Option<Layout>),
}
enum Decision {
    FileScope(Project),
    Dispatch(String),
    Reconcile(OperationId, String),
    Known(Outcome),
}

// Unlike Inspect this cut must never yield a Reconcile decision. Return
// successful receipts at top level so Channel applies its normal disclosure
// checks, including installed-client checks for private project/history data.
fn receipt(db: &mut Catalog, instance: Instance, operation: OperationId) -> io::Result<Outcome> {
    let Some(record) = db.inspect(&operation.to_string())? else {
        return Ok(Outcome::Refused(Refusal::Missing));
    };
    let intent = Intent::parse(&record.intent)?;
    if intent.instance != instance {
        return Ok(Outcome::Refused(Refusal::Stale));
    }
    let Some(body) = record.receipt else {
        return Ok(Outcome::Unpublished {});
    };
    Ok(match decode_receipt(&body, &intent, operation)? {
        Outcome::Refused(reason) => Outcome::RecordedRefusal(reason),
        outcome => outcome,
    })
}

fn lookup(
    db: &mut Catalog,
    instance: Instance,
    operation: OperationId,
    expected: Option<&Intent>,
) -> io::Result<Decision> {
    let Some(record) = db.inspect(&operation.to_string())? else {
        return Ok(Decision::Known(Outcome::Refused(Refusal::Missing)));
    };
    let intent = Intent::parse(&record.intent)?;
    if let Some(expected) = expected {
        // Pressure at admission is not part of the client's retry identity.
        if intent.instance != expected.instance
            || intent.digest != expected.digest
            || intent.transfer != expected.transfer
            || intent.promote != expected.promote
            || intent.rename != expected.rename
            || intent.gents_reorder != expected.gents_reorder
            || intent.history_link != expected.history_link
            || intent.relocation != expected.relocation
            || intent.file_create != expected.file_create
            || intent.adoption != expected.adoption
        {
            return Ok(Decision::Known(Outcome::Refused(Refusal::Conflict)));
        }
    }
    if intent.instance != instance && intent.for_keeper() {
        return Ok(Decision::Known(Outcome::Refused(Refusal::Stale)));
    }
    if let Some(receipt) = record.receipt {
        Ok(Decision::Known(decode_receipt(
            &receipt, &intent, operation,
        )?))
    } else if intent.gents_reorder || intent.file_create.is_some() {
        // Neither a current file nor the current native queue can prove
        // the effect of an interrupted reservation. Never redispatch it.
        Ok(Decision::Known(Outcome::Refused(Refusal::Unknown)))
    } else if intent.for_keeper() {
        Ok(Decision::Reconcile(operation, record.intent))
    } else {
        Err(io::ErrorKind::InvalidData.into())
    }
}
// Unlike a single changed tab, the set receipt carries the complete effect.
// Bind even its member order to the reserved request on reopen and inspect.
fn valid_set(
    intent: &Intent,
    instance: Instance,
    layout: Revision,
    tabs: &[TabVersion],
    request: impl FnOnce(Revision, Vec<TabVersion>) -> Action,
) -> bool {
    if instance != intent.instance
        || intent.rescue.is_some()
        || validate_tab_set(tabs).is_err()
        || layout.0 <= tabs.len() as u64
        || tabs.iter().any(|t| t.revision.0 < 2)
    {
        return false;
    }
    let prior = Revision(layout.0 - tabs.len() as u64);
    let members = tabs
        .iter()
        .map(|t| TabVersion {
            tab: t.tab,
            revision: Revision(t.revision.0 - 1),
        })
        .collect();
    digest(&request(prior, members)) == intent.digest
}

fn decode_receipt(receipt: &str, intent: &Intent, operation: OperationId) -> io::Result<Outcome> {
    retirement::read(receipt, intent, operation).map(|(outcome, _)| outcome)
}

fn validate_receipt(result: &Outcome, intent: &Intent, operation: OperationId) -> io::Result<()> {
    if intent.history_link {
        return match result {
            Outcome::GentsLinked(link)
                if history_link::valid(link, operation, intent)
                    && gents::valid_entry(&link.entry)
                    && gentrix_local::history_binding(link) == intent.digest =>
            {
                Ok(())
            }
            Outcome::SavedFolder(link)
                if history_link::valid(link, operation, intent)
                    && gentrix_local::recovery_folder::valid(&link.entry)
                    && gentrix_local::recovery_folder::binding(link) == intent.digest =>
            {
                Ok(())
            }
            _ => Err(io::ErrorKind::InvalidData.into()),
        };
    }
    if intent.relocation {
        return match result {
            Outcome::ProjectRelocated(change)
                if change.instance == intent.instance
                    && change.operation == operation
                    && gentrix_local::project::valid_relocation(change)
                    && gentrix_local::project::relocation_binding(change) == intent.digest =>
            {
                Ok(())
            }
            _ => Err(io::ErrorKind::InvalidData.into()),
        };
    }
    if let Some(expected) = intent.adoption {
        return match result {
            Outcome::Adopted(project)
                if gentrix_local::project::fingerprint(project) == expected =>
            {
                Ok(())
            }
            _ => Err(io::ErrorKind::InvalidData.into()),
        };
    }
    let instance = intent.instance;
    let valid = match result {
        Outcome::FileCreated(receipt) => intent
            .file_create
            .is_some_and(|project| receipt.valid(instance, operation, project, intent.digest)),
        Outcome::Refused(reason) if intent.file_create.is_some() => {
            create_file::definitive(*reason)
        }
        _ if intent.file_create.is_some() => false,
        Outcome::GentsReordered(receipt) => {
            intent.gents_reorder && receipt.valid(instance, operation, intent.digest)
        }
        _ if intent.gents_reorder => matches!(result, Outcome::Refused(Refusal::Conflict)),
        Outcome::RenamedSpace(receipt) => intent.rename.is_some_and(|(space, expected)| {
            receipt.instance == instance
                && receipt.operation == operation
                && receipt.space == space
                && expected.next() == Ok(receipt.revision)
                && receipt.revision.0 >= 2
        }),
        _ if intent.rename.is_some() => matches!(
            result,
            Outcome::Refused(
                Refusal::Missing
                    | Refusal::Stale
                    | Refusal::Invalid
                    | Refusal::Conflict
                    | Refusal::Exhausted
            )
        ),
        Outcome::Refused(e) => definitive(*e),
        Outcome::TransferredPane(receipt) => {
            let request = receipt.request;
            intent.transfer
                && intent.rescue.is_none()
                && request.operation == operation
                && request.instance == instance
                && request.receipt() == Ok(**receipt)
                && digest(&Action::TransferPane(request)) == intent.digest
        }
        _ if intent.transfer => false,
        Outcome::PromotedScratch(receipt) => {
            let request = receipt.request;
            intent.promote
                && request.target.instance == instance
                && request.operation == operation
                && request.expected.0 != 0
                && request.expected.next() == Ok(receipt.revision)
                && digest(&Action::PromoteScratch {
                    request: Box::new(request),
                    check: false,
                }) == intent.digest
        }
        _ if intent.promote => false,
        Outcome::Opened(t) => t.instance == instance && intent.rescue.is_none(),
        Outcome::CreatedSpace(c) => {
            c.instance == instance && c.revision.0 > 0 && intent.rescue.is_none()
        }
        Outcome::Changed(c) => {
            c.instance == instance
                && (c.closed.is_none()
                    || (c.revision.0 >= 3
                        && c.destination.is_none()
                        && c.hold.is_none()
                        && c.stops.is_empty()))
                && intent
                    .rescue
                    .is_none_or(|key| key.valid_recovery(c, operation, intent.digest))
        }
        Outcome::MovedTabs(m) => {
            m.source != m.destination
                && valid_set(intent, m.instance, m.layout, &m.tabs, |layout, tabs| {
                    Action::MoveTabs(MoveTabs {
                        operation,
                        instance,
                        source: m.source,
                        destination: m.destination,
                        layout,
                        tabs,
                    })
                })
        }
        Outcome::ParkedTabs(p) => {
            let hold = p.hold;
            hold.operation == operation
                && gentrix_core::layout::deadline(hold.accepted_ms, hold.seconds)
                    == Ok(hold.deadline_ms)
                && valid_set(intent, p.instance, p.layout, &p.tabs, |layout, tabs| {
                    Action::ParkTabs(ParkTabs {
                        operation,
                        instance,
                        source: p.source,
                        layout,
                        seconds: hold.seconds,
                        tabs,
                    })
                })
        }
        _ => false,
    };
    valid
        .then_some(())
        .ok_or_else(|| io::ErrorKind::InvalidData.into())
}
fn definitive(reason: Refusal) -> bool {
    matches!(
        reason,
        Refusal::LaunchFailed
            | Refusal::Cancelled
            | Refusal::Conflict
            | Refusal::Stale
            | Refusal::Invalid
            | Refusal::Exhausted
            | Refusal::Exited
            | Refusal::Denied
    )
}

fn saved(store: &Store) -> io::Result<Option<Box<SavedLayout>>> {
    store
        .load()?
        .map(|g| {
            let layout: Layout =
                decode(g.json.as_bytes()).map_err(|_| io::ErrorKind::InvalidData)?;
            gentrix_core::layout::validate(&layout).map_err(|_| io::ErrorKind::InvalidData)?;
            Ok(Box::new(SavedLayout {
                serial: Revision(g.serial),
                saved_unix_ms: Revision(g.saved_unix_ms),
                fallback: g.fallback,
                layout,
                later: Vec::new(),
                observed_exits: Vec::new(),
                observed_losses: Vec::new(),
            }))
        })
        .transpose()
}

fn transact(
    storage: &mut admission::Storage,
    instance: Instance,
    tx: Transaction,
) -> io::Result<Decision> {
    storage.check()?;
    match tx {
        Transaction::Saved => Ok(Decision::Known(Outcome::Saved(storage.snapshot()?))),
        Transaction::Interrupted(key) => Ok(Decision::Known(storage.interrupted(instance, key)?)),
        Transaction::EarlierLayouts => Ok(Decision::Known(storage.earlier.list(storage.head))),
        Transaction::FindRecovery(address) => Ok(Decision::Known(storage.earlier.find(
            instance,
            address,
            storage.snapshot()?.as_deref(),
        )?)),
        Transaction::EarlierLayout(serial, owner) => Ok(Decision::Known(
            match storage.earlier.get(storage.head, serial, owner)? {
                Some(cut) => Outcome::Saved(Some(cut)),
                None => Outcome::Refused(Refusal::Stale),
            },
        )),
        Transaction::EarlierEvidence(key) => {
            let saved = storage
                .earlier
                .get(storage.head, key.serial, key.target.instance)?;
            Ok(Decision::Known(storage.evidence(
                instance,
                key,
                saved.as_deref(),
            )))
        }
        Transaction::Journal => Ok(Decision::Known(Outcome::Journal(journal::limits(
            storage.db.remaining(),
        )))),
        Transaction::Pending => Ok(Decision::Known(Outcome::Pending(storage.pending.clone()))),
        Transaction::Receipt(op) => Ok(Decision::Known(receipt(&mut storage.db, instance, op)?)),
        Transaction::Projects => Ok(Decision::Known(Outcome::Projects(storage.projects.clone()))),
        Transaction::ReviewRelocation(operation, project, root) => Ok(Decision::Known(
            projects::review_move(storage, instance, operation, project, root)
                .unwrap_or_else(Outcome::Refused),
        )),
        Transaction::Relocate(change, observed) => {
            projects::relocate(storage, instance, change, observed)
        }
        Transaction::Review(mut review, identity) => {
            review.existing = projects::existing(&storage.projects, &review.root, identity);
            Ok(Decision::Known(Outcome::ProjectReview(review)))
        }
        Transaction::Adopt(operation, digest, candidate) => {
            projects::adopt(storage, instance, operation, digest, candidate)
        }
        Transaction::FileCreate(operation, digest, project, phase) => {
            let intent = Intent {
                file_create: Some(project),
                ..Intent::new(instance, digest)
            };
            if matches!(phase, NativePhase::Lookup) {
                if storage.db.contains(operation) {
                    return lookup(&mut storage.db, instance, operation, Some(&intent));
                }
                return Ok(match storage.projects.iter().find(|p| p.id == project) {
                    Some(saved) => Decision::FileScope(saved.clone()),
                    None => Decision::Known(Outcome::Refused(Refusal::Missing)),
                });
            }
            journal::admit(
                storage,
                operation,
                intent,
                false,
                matches!(phase, NativePhase::Check),
                None,
            )
        }
        Transaction::Native(operation, digest, phase) => {
            let intent = Intent {
                gents_reorder: true,
                ..Intent::new(instance, digest)
            };
            if matches!(phase, NativePhase::Lookup) {
                return lookup(&mut storage.db, instance, operation, Some(&intent));
            }
            journal::admit(
                storage,
                operation,
                intent,
                false,
                matches!(phase, NativePhase::Check),
                None,
            )
        }
        Transaction::Reserve {
            operation,
            digest,
            transfer,
            promote,
            rename,
            initial,
            check_only,
            project,
            edit,
        } => {
            let intent = Intent {
                transfer,
                promote,
                rename,
                ..Intent::new(instance, digest)
            };
            // A later relocation must not hide an already decided binding.
            if promote && !check_only && storage.db.contains(operation) {
                return lookup(&mut storage.db, instance, operation, Some(&intent));
            }
            if let Some((id, hash)) = project
                && !storage
                    .projects
                    .iter()
                    .any(|p| p.id == id && gentrix_local::project::fingerprint(p) == hash)
            {
                return Ok(Decision::Known(Outcome::Refused(Refusal::Stale)));
            }
            journal::admit(storage, operation, intent, initial, check_only, edit)
        }
        Transaction::HistoryLookup(operation, hash) => {
            history_link::prior(storage, instance, operation, hash)
        }
        Transaction::HistoryLink(link, check) => history_link::save(storage, instance, link, check),
        Transaction::References(task, target, project) => {
            Ok(Decision::Known(Outcome::TaskReferences {
                task,
                target,
                references: storage.links.references(task, target, project),
            }))
        }
        Transaction::Linked(task, target, kind) => {
            history_link::get(storage, instance, task, target, kind)
        }
        Transaction::Origin(origin) => history_link::origins(storage, instance, origin),
        Transaction::SessionLinks(scope) => history_link::session_links(storage, instance, scope),
        Transaction::Inspect(op) => lookup(&mut storage.db, instance, op, None),
        Transaction::Publish(operation, intent, outcome, layout) => {
            // Inspect can finish a pending reservation as well as read a
            // published one. Check the same evidence before sealing either cut.
            let original = Intent::parse(&intent)?;
            validate_receipt(&outcome, &original, operation)?;
            let receipt = retirement::seal(operation, &original, &outcome, layout.as_ref())?;
            if let Some(layout) = layout {
                if !original.for_keeper() {
                    return Err(io::ErrorKind::InvalidData.into());
                }
                gentrix_core::layout::validate(&layout).map_err(|_| io::ErrorKind::InvalidData)?;
                // Concurrent launches may reach this queue out of order. Never
                // let a late reply roll a newer layout back to an earlier cut.
                match storage.snapshot()? {
                    Some(old)
                        if old.layout.instance == instance
                            && old.layout.revision >= layout.revision =>
                    {
                        if old.layout.revision == layout.revision && old.layout != layout {
                            return Err(io::ErrorKind::InvalidData.into());
                        }
                    }
                    prior => {
                        // Publish the displaced keeper first. A failed cutover
                        // must leave at least one durable copy of its tree.
                        if let Some(old) = prior
                            && old.layout.instance != instance
                        {
                            storage.earlier.retain(*old)?;
                        }
                        let head = storage.store.publish(&serde_json::to_string(&layout)?)?;
                        storage.head = Some(Revision(head.serial));
                    }
                }
            }
            storage
                .db
                .publish(&operation.to_string(), &intent, &receipt)?;
            if let Outcome::Opened(target) = *outcome {
                storage.exits.opened(&mut storage.db, target, operation)?;
            }
            storage.pending.retain(|entry| entry.operation != operation);
            // A definitive refusal (e.g. an End preflight already held the
            // gate) leaves the hold intact. Never free an ambiguous attempt.
            if matches!(*outcome, Outcome::Refused(_))
                && let Some(key) = original.rescue
            {
                key.release(&mut storage.rescues, operation);
            }
            Ok(Decision::Known(*outcome))
        }
    }
}
enum Work {
    Request {
        txn: Transaction,
        reply: mpsc::Sender<io::Result<Decision>>,
    },
    Observed(RunObservation),
}
struct Writer {
    queue: mpsc::SyncSender<Work>,
    fault: Arc<OnceLock<(StorageFault, StorageStage)>>,
    roots: Option<Mutex<admission::Roots>>,
}
impl Writer {
    fn reason(&self) -> Option<StorageFault> {
        self.fault.get().map(|&(reason, _)| reason)
    }

    fn blocked(&self, error: mpsc::RecvTimeoutError, deadline: StorageStage) {
        let stage = match error {
            mpsc::RecvTimeoutError::Timeout => deadline,
            mpsc::RecvTimeoutError::Disconnected => StorageStage::WorkerStopped,
        };
        let _ = self.fault.set((StorageFault::Unavailable, stage));
    }

    fn start(peer: &mut Peer) -> io::Result<Self> {
        let instance = peer.instance;
        let Outcome::KeeperWitness(operations) = peer.call(Action::KeeperWitness {}, &[])? else {
            return Err(io::Error::other("keeper cannot attest live operations"));
        };
        let (queue, receiver) = mpsc::sync_channel::<Work>(64);
        let (ready, started) = mpsc::channel();
        let mut writer = Self {
            queue,
            fault: Arc::default(),
            roots: None,
        };
        let fault = writer.fault.clone();
        thread::Builder::new()
            .name("catalog".into())
            .spawn(move || {
                // Even empty catalog/layout directories count as prior state.
                // Verify the kit before creating either, and don't start a late
                // initialization after the node has entered rescue mode.
                if gentrix_catalog::prepare_runtime().is_err() {
                    eprintln!("Cannot load the pinned DefraDB runtime. Repair the installation and restart gentrix-node.");
                    let _ = fault.set((StorageFault::Unavailable, StorageStage::Runtime));
                    return;
                }
                if fault.get().is_some() {
                    return;
                }
                let mut storage = match admission::open(instance, operations) {
                    Ok(storage) => storage,
                    Err(error) => {
                        let _ = fault.set((admission::fault(&error), StorageStage::Open));
                        return;
                    }
                };
                if ready.send(storage.roots.clone()).is_err() {
                    return;
                }
                for work in receiver {
                    if fault.get().is_some() {
                        break;
                    }
                    match work {
                        Work::Request { txn, reply } => {
                            let result = transact(&mut storage, instance, txn);
                            if let Err(error) = &result {
                                let _ = fault.set((admission::fault(error), StorageStage::Request));
                            }
                            let _ = reply.send(result);
                        }
                        Work::Observed(fact) => {
                            if fact.target.instance != instance {
                                let _ = fault.set((StorageFault::Damaged, StorageStage::Observation));
                            } else if let Err(error) = storage
                                .check()
                                .and_then(|_| storage.exits.record(&mut storage.db, fact))
                            {
                                let _ = fault.set((admission::fault(&error), StorageStage::Observation));
                            }
                        }
                    }
                }
            })?;
        // A stalled volume must not indefinitely prevent a rescue attachment.
        match started.recv_timeout(Duration::from_secs(3)) {
            Ok(roots) => writer.roots = Some(Mutex::new(roots)),
            Err(error) => writer.blocked(error, StorageStage::StartupDeadline),
        }
        if let Some((reason, stage)) = writer.fault.get() {
            eprintln!(
                "Private storage blocked ({reason:?}) at {stage:?}; serving live terminals only"
            );
        }
        Ok(writer)
    }
    fn apply(&self, txn: Transaction) -> Result<Decision, Refusal> {
        if self.fault.get().is_some() {
            return Err(Refusal::StorageBlocked);
        }
        let deciding = matches!(
            txn,
            Transaction::Adopt(..) | Transaction::HistoryLink(_, false)
        );
        let (reply, rx) = mpsc::channel();
        self.queue
            .try_send(Work::Request { txn, reply })
            .map_err(|e| match e {
                mpsc::TrySendError::Full(_) => Refusal::Busy,
                _ => {
                    let _ = self
                        .fault
                        .set((StorageFault::Unavailable, StorageStage::WorkerStopped));
                    Refusal::StorageBlocked
                }
            })?;
        match rx.recv_timeout(Duration::from_secs(3)) {
            Ok(Ok(decision)) => Ok(decision),
            Ok(Err(_)) if deciding => Err(Refusal::Unknown),
            Ok(Err(_)) => Err(Refusal::StorageBlocked),
            Err(error) => {
                self.blocked(error, StorageStage::RequestDeadline);
                Err(Refusal::Unknown)
            }
        }
    }
    fn native(
        &self,
        operation: OperationId,
        digest: [u8; 32],
        phase: NativePhase,
    ) -> Result<Decision, Refusal> {
        self.apply(Transaction::Native(operation, digest, phase))
    }
    fn execute(&self, peer: &mut Peer, action: Action, bytes: &[u8]) -> Result<Outcome, Refusal> {
        let call = |peer: &mut Peer, action, bytes: &[u8]| {
            peer.call(action, bytes).map_err(|_| Refusal::Unknown)
        };
        let catalog_only = |txn| match self.apply(txn)? {
            Decision::Known(outcome) => Ok(outcome),
            _ => unreachable!(),
        };
        match action {
            Action::Projects {} => return catalog_only(Transaction::Projects),
            Action::Journal {} => return catalog_only(Transaction::Journal),
            Action::Footprint {} | Action::Capacity {} => {
                // One probe at a time outside mutation admission. A storage
                // fault blocks traversal, not a check of still-pinned mounts.
                let roots = self.roots.as_ref().ok_or(Refusal::StorageBlocked)?;
                let roots = roots.try_lock().map_err(|_| Refusal::Busy)?;
                if matches!(action, Action::Capacity {}) {
                    return roots.capacity().map_err(|_| Refusal::Unknown);
                }
                if self.fault.get().is_some() {
                    return Err(Refusal::StorageBlocked);
                }
                let sample = roots.footprint().map_err(|_| Refusal::Unknown)?;
                if self.fault.get().is_some() {
                    return Err(Refusal::StorageBlocked);
                }
                return Ok(sample);
            }
            Action::Pending {} => return catalog_only(Transaction::Pending),
            Action::Receipt { operation } => return catalog_only(Transaction::Receipt(operation)),
            Action::Saved {} => return catalog_only(Transaction::Saved),
            Action::Interrupted(key) => return catalog_only(Transaction::Interrupted(key)),
            Action::EarlierLayouts {} => return catalog_only(Transaction::EarlierLayouts),
            Action::EarlierLayout { serial, instance } => {
                return catalog_only(Transaction::EarlierLayout(serial, instance));
            }
            Action::EarlierEvidence(key) => return catalog_only(Transaction::EarlierEvidence(key)),
            Action::FindRecovery(task) => {
                return catalog_only(Transaction::FindRecovery(earlier::Lookup::Task(task)));
            }
            Action::FindRecoveryTarget(target) => {
                return catalog_only(Transaction::FindRecovery(earlier::Lookup::Target(target)));
            }
            Action::TaskReferences { task, target } => {
                if target.instance != peer.instance {
                    return Err(Refusal::Stale);
                }
                // The keeper supplies the binding, never the caller's folder or
                // a former placement. The node reads only immutable link pins.
                let location = match call(peer, Action::Resolve(Selector::Task(task)), &[])? {
                    Outcome::Located(location)
                        if location.task == task && location.target == target =>
                    {
                        location
                    }
                    Outcome::Refused(reason) => return Err(reason),
                    _ => return Err(Refusal::Stale),
                };
                return catalog_only(Transaction::References(task, target, location.project));
            }
            Action::GentsSessionLinks(scope) => {
                if !gents::valid_scope(&scope) {
                    return Err(Refusal::Invalid);
                }
                return catalog_only(Transaction::SessionLinks(scope));
            }
            Action::GentsLinked { task, target } => {
                return catalog_only(Transaction::Linked(task, target, history_link::Kind::Gents));
            }
            Action::SavedFolder { task, target } => {
                return catalog_only(Transaction::Linked(
                    task,
                    target,
                    history_link::Kind::Folder,
                ));
            }
            Action::ReviewProject { path } => {
                let (review, identity) = gentrix_local::project::review(path)?;
                return catalog_only(Transaction::Review(Box::new(review), identity));
            }
            Action::ReviewRelocation {
                operation,
                project,
                root,
            } => {
                let outcome =
                    catalog_only(Transaction::ReviewRelocation(operation, project, root))?;
                if let Outcome::RelocationReview(change) = &outcome {
                    projects::observe_move(change)?;
                }
                return Ok(outcome);
            }
            Action::RelocateProject(change) => {
                let observed = projects::observe_move(&change);
                return catalog_only(Transaction::Relocate(change, observed));
            }
            Action::AdoptProject { .. } => {
                let hash = digest(&action);
                let Action::AdoptProject {
                    operation,
                    path,
                    review,
                } = action
                else {
                    unreachable!()
                };
                let candidate = projects::candidate(path, &review);
                return catalog_only(Transaction::Adopt(operation, hash, candidate));
            }
            _ => (),
        }
        let (op, txn) = match &action {
            Action::Storage {} => {
                let (fault, stage) = self.fault.get().copied().unzip();
                return Ok(Outcome::Storage { fault, stage });
            }
            Action::KeeperWitness {} => return Err(Refusal::Denied),
            Action::TemporaryOpen {
                instance,
                fault,
                name,
                ..
            } => {
                if *instance != peer.instance || self.reason() != Some(*fault) {
                    return Err(Refusal::Stale);
                }
                validate_purpose(name)?;
                // The keeper has a separate, bounded reservation namespace.
                // Never run these through durable intent or publication.
                return call(peer, action, &[]);
            }
            Action::ReviewArrangement { .. }
            | Action::ReviewEnd { .. }
            | Action::ReviewStop { .. }
            | Action::ReviewClose { .. }
            | Action::Cancel { .. }
                if self.fault.get().is_some() =>
            {
                return Err(Refusal::StorageBlocked);
            }
            Action::Allocation { .. } | Action::ProgramSplit(_) | Action::PromoteScratch { .. } => {
                let pin = |p: &Project| (p.id, gentrix_local::project::fingerprint(p));
                let (operation, instance, initial, project, check) = match &action {
                    Action::Allocation { request, check } => {
                        request.validate()?;
                        (
                            request.launch.operation,
                            request.launch.instance,
                            request.origin == ShellOrigin::Initial,
                            request.project.as_ref().map(pin),
                            *check,
                        )
                    }
                    Action::ProgramSplit(request) => {
                        request.validate()?;
                        (
                            request.launch.operation,
                            request.launch.instance,
                            false,
                            request.project.as_ref().map(pin),
                            false,
                        )
                    }
                    Action::PromoteScratch { request, check } => (
                        request.operation,
                        request.target.instance,
                        false,
                        Some((request.project, request.pin)),
                        *check,
                    ),
                    _ => unreachable!(),
                };
                if instance != peer.instance {
                    return Err(Refusal::Stale);
                }
                let tx = Transaction::Reserve {
                    operation,
                    digest: digest(&action),
                    transfer: false,
                    promote: matches!(action, Action::PromoteScratch { .. }),
                    rename: None,
                    initial,
                    check_only: check,
                    project,
                    edit: None,
                };
                if check {
                    let answer = catalog_only(tx)?;
                    if answer
                        != (Outcome::Unreserved {
                            operation,
                            instance,
                        })
                    {
                        return Ok(answer);
                    }
                    return call(peer, action, &[]);
                }
                (operation, tx)
            }
            Action::Open(launch)
            | Action::OpenManaged { launch, .. }
            | Action::OpenIn { launch, .. }
            | Action::ProgramTab { launch, .. }
            | Action::OpenProject { launch, .. }
            | Action::SplitProject { launch, .. }
            | Action::Initialize(launch)
            | Action::Split { launch, .. } => {
                launch.validate()?;
                if let Action::OpenManaged { budget, .. } = &action {
                    budget.validate()?;
                }
                if launch.instance != peer.instance {
                    return Err(Refusal::Stale);
                }
                (
                    launch.operation,
                    Transaction::Reserve {
                        operation: launch.operation,
                        digest: digest(&action),
                        transfer: false,
                        promote: false,
                        rename: None,
                        initial: matches!(action, Action::Initialize(_)),
                        check_only: false,
                        edit: None,
                        project: match &action {
                            Action::OpenProject { project, .. }
                            | Action::SplitProject { project, .. } => {
                                if launch.cwd != project.root {
                                    return Err(Refusal::Invalid);
                                }
                                Some((project.id, gentrix_local::project::fingerprint(project)))
                            }
                            _ => None,
                        },
                    },
                )
            }
            Action::CreateSpace {
                operation,
                instance,
                ..
            }
            | Action::RenameSpace {
                operation,
                instance,
                ..
            }
            | Action::MoveTabs(MoveTabs {
                operation,
                instance,
                ..
            })
            | Action::ParkTabs(ParkTabs {
                operation,
                instance,
                ..
            })
            | Action::TransferPane(TransferPane {
                operation,
                instance,
                ..
            })
            | Action::Edit(Edit {
                operation,
                instance,
                ..
            }) => {
                if *instance != peer.instance {
                    return Err(Refusal::Stale);
                }
                match &action {
                    Action::MoveTabs(group) => validate_tab_set(&group.tabs)?,
                    Action::TransferPane(request) => {
                        request.receipt()?;
                    }
                    Action::ParkTabs(group) => {
                        validate_tab_set(&group.tabs)?;
                        gentrix_core::layout::deadline(Revision(0), group.seconds)?;
                    }
                    _ => (),
                }
                (
                    *operation,
                    Transaction::Reserve {
                        operation: *operation,
                        digest: digest(&action),
                        transfer: matches!(action, Action::TransferPane(_)),
                        promote: false,
                        rename: match &action {
                            Action::RenameSpace {
                                space, expected, ..
                            } => Some((*space, *expected)),
                            _ => None,
                        },
                        initial: false,
                        check_only: false,
                        project: None,
                        edit: match &action {
                            Action::Edit(edit) => Some(*edit),
                            _ => None,
                        },
                    },
                )
            }
            Action::Inspect { operation } => (*operation, Transaction::Inspect(*operation)),
            _ => return call(peer, action, bytes),
        };
        let renaming = matches!(action, Action::RenameSpace { .. });
        let (intent, outcome) = match self.apply(txn)? {
            Decision::FileScope(_) => unreachable!(),
            Decision::Known(outcome) => return Ok(outcome),
            Decision::Dispatch(intent) => (intent, call(peer, action, &[])?),
            Decision::Reconcile(operation, intent) => {
                // Absence after intent is not permission to perform the effect again.
                let outcome = call(peer, Action::Inspect { operation }, &[])?;
                if outcome == Outcome::Refused(Refusal::Missing) {
                    return Err(Refusal::Unknown);
                }
                (intent, outcome)
            }
        };
        let layout = match outcome {
            Outcome::Opened(_)
            | Outcome::Changed(_)
            | Outcome::MovedTabs(_)
            | Outcome::ParkedTabs(_)
            | Outcome::TransferredPane(_)
            | Outcome::PromotedScratch(_)
            | Outcome::RenamedSpace(_)
            | Outcome::CreatedSpace(_) => {
                let Outcome::Tabs { layout, .. } = call(peer, Action::Tabs {}, &[])? else {
                    return Err(Refusal::Unknown);
                };
                if layout.instance != peer.instance {
                    return Err(Refusal::Unknown);
                }
                if let Outcome::RenamedSpace(receipt) = &outcome
                    && (layout.renames.is_none()
                        || layout.revision < receipt.revision
                        || !layout.spaces.iter().any(|s| s.id == receipt.space))
                {
                    return Err(Refusal::Unknown);
                }
                if let Outcome::TransferredPane(receipt) = &outcome
                    && (layout.retired.is_none() || layout.revision < receipt.layout)
                {
                    return Err(Refusal::Unknown);
                }
                if let Outcome::PromotedScratch(receipt) = &outcome
                    && !layout.tasks.iter().any(|b| {
                        b.task == receipt.request.task
                            && b.run == receipt.request.target.run
                            && b.project == Some(receipt.request.project)
                    })
                {
                    return Err(Refusal::Unknown);
                }
                if let Outcome::Changed(c) = &outcome
                    && let Some(pane) = c.closed
                    && !layout.closed.iter().any(|p| {
                        p.target.pane == pane
                            && p.operation == op
                            && p.tab == c.tab
                            && p.revision == c.revision
                    })
                {
                    return Err(Refusal::Unknown);
                }
                Some(layout)
            }
            // Only a direct refusal can prove an absent rename target. A
            // missing inspection above remains an unknown operation.
            Outcome::Refused(Refusal::Missing) if renaming => None,
            Outcome::Refused(reason) if definitive(reason) => None,
            _ => return Ok(outcome),
        };
        match self
            .apply(Transaction::Publish(op, intent, Box::new(outcome), layout))
            .map_err(|_| Refusal::Unknown)?
        {
            Decision::Known(o) => Ok(o),
            _ => unreachable!(),
        }
    }
}
fn main() -> io::Result<()> {
    let args = env::args().skip(1).collect::<Vec<_>>();
    let expected = match args.as_slice() {
        [] => None,
        [flag, boot, keeper] if flag == "--reconnect" => Some(Instance {
            boot: boot.parse().map_err(io::Error::other)?,
            keeper: keeper.parse().map_err(io::Error::other)?,
        }),
        _ => {
            return Err(io::Error::other(
                "usage: gentrix-node [--reconnect BOOT KEEPER]",
            ));
        }
    };
    let started = std::time::Instant::now();
    let listener = Listener::bind(Service::Node)?;
    let mut keeper = Peer::connect(Service::Keeper)?;
    let instance = keeper.instance;
    if expected.is_some_and(|prior| prior != instance) {
        return Err(io::Error::other("keeper changed; reconnect refused"));
    }
    let writer = Writer::start(&mut keeper)?;
    if writer.fault.get().is_none() && keeper.supports("events.follow") {
        let queue = writer.queue.clone();
        thread::Builder::new()
            .name("run-observer".into())
            .spawn(move || {
                if exits::follow(keeper, queue).is_err() {
                    eprintln!(
                        "Keeper feed unavailable; unobserved exits and owner losses remain unknown"
                    );
                }
            })?;
    } else {
        drop(keeper);
    }
    println!("gentrix-node ready");
    listener.serve(move |mut client: Channel| {
        let mut peer = client.accept_client(instance)?;
        loop {
            let (request, bytes) = client.next_request()?;
            if matches!(
                request.action,
                Action::Follow { .. }
                    | Action::FollowEvents { .. }
                    | Action::FollowPressure { .. }
                    | Action::Events { .. }
                    | Action::Wait { .. }
                    | Action::WaitExit { .. }
                    | Action::WaitOutput { .. }
                    | Action::Watch { .. }
                    | Action::Viewport { after: Some(_), .. }
            ) {
                // Drop the upstream stream if the reader leaves during a wait.
                let outcome = peer.forward_subscription(request.action, &client)?;
                // Queue a witnessed exit before replying, even if the event
                // consumer hasn't run yet. Never stall a wait on storage.
                if let Outcome::Status(status) = &outcome
                    && let Some(code) = status.exit
                {
                    let _ = writer.queue.try_send(Work::Observed(RunObservation {
                        target: status.target,
                        code: Some(code),
                        drained: status.eof,
                        workload_oom: None,
                        owner_loss: None,
                    }));
                }
                client.respond(request.call_id, outcome)?;
                continue;
            }
            if matches!(
                request.action,
                Action::GentsAdapter {}
                    | Action::GentsRuntime {}
                    | Action::GentsContinuation(_)
                    | Action::GentsList {}
                    | Action::GentsShow(_)
                    | Action::GentsRequests { .. }
                    | Action::GentsRequestCheck(_)
                    | Action::GentsInbox {}
                    | Action::GentsQuestions(_)
                    | Action::GentsQuestion(_)
                    | Action::GentsQuestionState(_)
                    | Action::GentsQueue(_)
                    | Action::GentsMessage(_)
                    | Action::GentsReply(_)
                    | Action::GentsUsage(_)
                    | Action::GentsTools(_)
            ) {
                let outcome = if !client.review_client()? {
                    Outcome::Refused(Refusal::Denied)
                } else {
                    gents::inspect(&client, request.action)
                };
                client.respond(request.call_id, outcome)?;
                continue;
            }
            if matches!(request.action, Action::Describe {}) {
                let description = client.description(instance, writer.reason())?;
                client.respond(request.call_id, description)?;
                continue;
            }
            if matches!(
                request.action,
                Action::ReviewEnd { .. }
                    | Action::AdmitBuild(_)
                    | Action::Report { .. }
                    | Action::GentsLink { .. }
                    | Action::GentsLinked { .. }
                    | Action::TaskReferences { .. }
                    | Action::GentsLinkCheck { .. }
                    | Action::GentsOrigin(_)
                    | Action::GentsSessionLinks(_)
                    | Action::EarlierLayouts {}
                    | Action::EarlierLayout { .. }
                    | Action::EarlierEvidence(_)
                    | Action::FindRecovery(_)
                    | Action::FindRecoveryTarget(_)
                    | Action::SaveFolder { .. }
                    | Action::SavedFolder { .. }
                    | Action::Power {
                        change: Some(_),
                        ..
                    }
                    | Action::BuildGate {
                        change: Some(_),
                        ..
                    }
                    | Action::CreateFile { .. }
                    | Action::ProgramTab { .. }
                    | Action::ProgramSplit(_)
                    | Action::ReviewRelocation { .. }
                    | Action::RelocateProject(_)
                    | Action::PromoteScratch { .. }
                    | Action::ReviewStop { .. }
                    | Action::ReviewEmergency(_)
                    | Action::EmergencyStop { .. }
                    | Action::ReviewClose { .. }
                    | Action::Edit(Edit {
                        change: Change::End { .. } | Change::Stop { .. } | Change::Close { .. },
                        ..
                    })
            ) && !client.review_client()?
            {
                client.respond(request.call_id, Outcome::Refused(Refusal::Denied))?;
                continue;
            }
            let outcome = match request.action {
                Action::Components {} => {
                    // Only ask the keeper already pinned to this stream. Never
                    // start another service or consult the catalog for a version.
                    let keeper = match peer.call(Action::Components {}, &[])? {
                        Outcome::Components {
                            node: None,
                            keeper: Some(service),
                        } => Some(service),
                        Outcome::Refused(Refusal::Unsupported) => None,
                        _ => return Err(io::ErrorKind::InvalidData.into()),
                    };
                    Outcome::Components {
                        node: Some(RunningService {
                            version: env!("CARGO_PKG_VERSION").into(),
                            protocol: VERSION,
                            uptime_seconds: Revision(started.elapsed().as_secs()),
                        }),
                        keeper,
                    }
                }
                Action::Report { pid, .. } if pid != client.peer_pid()? => {
                    Outcome::Refused(Refusal::Denied)
                }
                Action::AdmitBuild(request) if request.pid != client.peer_pid()? => {
                    Outcome::Refused(Refusal::Denied)
                }
                Action::CreateFile { request, review } => {
                    create_file::run(&writer, instance, request, review)
                        .unwrap_or_else(Outcome::Refused)
                }
                Action::GentsOrigin(route) => match gents::origin(&client, *route) {
                    Ok(origin) => match writer.apply(Transaction::Origin(Box::new(origin))) {
                        Ok(Decision::Known(result)) => result,
                        Err(reason) => Outcome::Refused(reason),
                        _ => unreachable!(),
                    },
                    Err(issue) => Outcome::GentsUnavailable(issue),
                },
                Action::GentsLinkCheck { task, target } => {
                    history_link::check_gents(&client, &writer, task, target)
                        .unwrap_or_else(Outcome::Refused)
                }
                Action::GentsLink { request, check } => history_link::run(
                    &client,
                    &writer,
                    &mut peer,
                    history_link::Link::Gents(request),
                    check,
                )
                .unwrap_or_else(Outcome::Refused),
                Action::SaveFolder { request, check } => history_link::run(
                    &client,
                    &writer,
                    &mut peer,
                    history_link::Link::Folder(request),
                    check,
                )
                .unwrap_or_else(Outcome::Refused),
                Action::GentsReorder { request, check } => {
                    if client.review_client()? {
                        gents::reorder(&client, &writer, peer.instance, request, check)
                    } else {
                        Outcome::Refused(Refusal::Denied)
                    }
                }
                action => writer
                    .execute(&mut peer, action, &bytes)
                    .unwrap_or_else(Outcome::Refused),
            };
            let uncertain = outcome == Outcome::Refused(Refusal::Unknown);
            client.respond(request.call_id, outcome)?;
            if uncertain {
                return Ok(());
            }
        }
    })
}
