//! Layout effects use the catalog writer. An attached view uses its own
//! keeper stream and cannot be queued behind a database write.
use gentrix_catalog::{Catalog, checkpoint::Store};
use gentrix_local::{Channel, Listener, Peer, Service, digest, private_dir};
use gentrix_protocol::*;
use serde::{Deserialize, Serialize};
use std::{env, io, path::PathBuf, sync::mpsc, thread};

#[derive(Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Intent {
    version: u16,
    instance: Instance,
    digest: [u8; 32],
}

enum Transaction {
    Reserve {
        operation: OperationId,
        digest: [u8; 32],
        initial: bool,
    },
    Inspect(OperationId),
    Saved,
    Publish(OperationId, String, Box<Outcome>, Option<Layout>),
}
enum Decision {
    Dispatch(String),
    Reconcile(OperationId, String),
    Known(Outcome),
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
    let intent: Intent =
        decode(record.intent.as_bytes()).map_err(|_| io::ErrorKind::InvalidData)?;
    if intent.version != VERSION || intent.instance != instance {
        return Ok(Decision::Known(Outcome::Refused(Refusal::Stale)));
    }
    if expected.is_some_and(|value| value != &intent) {
        return Ok(Decision::Known(Outcome::Refused(Refusal::Conflict)));
    }
    if let Some(receipt) = record.receipt {
        let result =
            decode::<Outcome>(receipt.as_bytes()).map_err(|_| io::ErrorKind::InvalidData)?;
        match &result {
            Outcome::Opened(t) if t.instance == instance => (),
            Outcome::Changed(c) if c.instance == instance => (),
            Outcome::Refused(e) if definitive(*e) => (),
            _ => return Err(io::ErrorKind::InvalidData.into()),
        }
        Ok(Decision::Known(result))
    } else {
        Ok(Decision::Reconcile(operation, record.intent))
    }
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
            }))
        })
        .transpose()
}

fn transact(
    db: &mut Catalog,
    store: &mut Store,
    instance: Instance,
    tx: Transaction,
) -> io::Result<Decision> {
    match tx {
        Transaction::Saved => Ok(Decision::Known(Outcome::Saved(saved(store)?))),
        Transaction::Reserve {
            operation,
            digest,
            initial,
        } => {
            if initial && (db.has_operations() || store.load()?.is_some()) {
                return Ok(Decision::Known(Outcome::Unchanged {}));
            }
            let intent = Intent {
                version: VERSION,
                instance,
                digest,
            };
            let json = serde_json::to_string(&intent)?;
            match db.reserve(&operation.to_string(), &json) {
                Ok(true) => Ok(Decision::Dispatch(json)),
                Ok(false) => lookup(db, instance, operation, Some(&intent)),
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {
                    Ok(Decision::Known(Outcome::Refused(Refusal::Conflict)))
                }
                Err(e) => Err(e),
            }
        }
        Transaction::Inspect(op) => lookup(db, instance, op, None),
        Transaction::Publish(operation, intent, outcome, layout) => {
            if let Some(layout) = layout {
                gentrix_core::layout::validate(&layout).map_err(|_| io::ErrorKind::InvalidData)?;
                // Concurrent launches may reach this queue out of order. Never
                // let a late reply roll a newer layout back to an earlier cut.
                match saved(store)? {
                    Some(old)
                        if old.layout.instance == instance
                            && old.layout.revision >= layout.revision =>
                    {
                        if old.layout.revision == layout.revision && old.layout != layout {
                            return Err(io::ErrorKind::InvalidData.into());
                        }
                    }
                    _ => {
                        store.publish(&serde_json::to_string(&layout)?)?;
                    }
                }
            }
            db.publish(
                &operation.to_string(),
                &intent,
                &serde_json::to_string(&outcome)?,
            )?;
            Ok(Decision::Known(*outcome))
        }
    }
}
struct Work {
    txn: Transaction,
    reply: mpsc::Sender<io::Result<Decision>>,
}
struct Writer(mpsc::SyncSender<Work>);
impl Writer {
    fn start(instance: Instance) -> io::Result<Self> {
        let dir = env::var_os("XDG_STATE_HOME")
            .map(PathBuf::from)
            .or_else(|| env::var_os("HOME").map(|h| PathBuf::from(h).join(".local/state")))
            .ok_or_else(|| io::Error::other("set XDG_STATE_HOME"))?
            .join("gentrix");
        private_dir(&dir)?;
        let (sender, receiver) = mpsc::sync_channel::<Work>(64);
        let (ready, started) = mpsc::channel();
        thread::Builder::new()
            .name("catalog".into())
            .spawn(move || {
                let open = || -> io::Result<_> {
                    let store = Store::open(&dir.join("layouts"))?;
                    let prior = saved(&store)?;
                    let catalog = dir.join("catalog");
                    if prior.is_some() && !catalog.try_exists()? {
                        return Err(io::Error::other("layout exists but catalog is missing"));
                    }
                    Ok((Catalog::open(&catalog)?, store))
                };
                let (mut db, mut store) = match open() {
                    Ok(pair) => pair,
                    Err(e) => {
                        let _ = ready.send(Err(e));
                        return;
                    }
                };
                let _ = ready.send(Ok(()));
                for work in receiver {
                    let _ = work
                        .reply
                        .send(transact(&mut db, &mut store, instance, work.txn));
                }
            })?;
        started
            .recv()
            .map_err(|_| io::Error::other("catalog owner stopped"))??;
        Ok(Self(sender))
    }
    fn apply(&self, txn: Transaction) -> Result<Decision, Refusal> {
        let (reply, rx) = mpsc::channel();
        self.0.try_send(Work { txn, reply }).map_err(|e| match e {
            mpsc::TrySendError::Full(_) => Refusal::Busy,
            _ => Refusal::Offline,
        })?;
        rx.recv()
            .map_err(|_| Refusal::Unknown)?
            .map_err(|_| Refusal::Unknown)
    }
    fn execute(&self, peer: &mut Peer, action: Action, bytes: &[u8]) -> Result<Outcome, Refusal> {
        let call = |peer: &mut Peer, action, bytes: &[u8]| {
            peer.call(action, bytes).map_err(|_| Refusal::Unknown)
        };
        let (op, txn) = match &action {
            Action::Open(launch) | Action::Initialize(launch) | Action::Split { launch, .. } => {
                launch.validate()?;
                if launch.instance != peer.instance {
                    return Err(Refusal::Stale);
                }
                (
                    launch.operation,
                    Transaction::Reserve {
                        operation: launch.operation,
                        digest: digest(&action),
                        initial: matches!(action, Action::Initialize(_)),
                    },
                )
            }
            Action::Edit(e) => {
                if e.instance != peer.instance {
                    return Err(Refusal::Stale);
                }
                (
                    e.operation,
                    Transaction::Reserve {
                        operation: e.operation,
                        digest: digest(&action),
                        initial: false,
                    },
                )
            }
            Action::Inspect { operation } => (*operation, Transaction::Inspect(*operation)),
            Action::Saved {} => {
                return match self.apply(Transaction::Saved)? {
                    Decision::Known(outcome) => Ok(outcome),
                    _ => unreachable!(),
                };
            }
            _ => return call(peer, action, bytes),
        };
        let (intent, outcome) = match self.apply(txn)? {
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
            Outcome::Opened(_) | Outcome::Changed(_) => {
                let Outcome::Tabs { layout, .. } = call(peer, Action::Tabs {}, &[])? else {
                    return Err(Refusal::Unknown);
                };
                if layout.instance != peer.instance {
                    return Err(Refusal::Unknown);
                }
                Some(layout)
            }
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
    let listener = Listener::bind(Service::Node)?;
    let instance = Peer::connect(Service::Keeper)?.instance;
    let writer = Writer::start(instance)?;
    println!("gentrix-node ready");
    listener.serve(move |mut client: Channel| {
        let mut peer = Peer::connect(Service::Keeper)?;
        if peer.instance != instance {
            return Err(io::Error::other("keeper changed; restart the coordinator"));
        }
        client.accept(Role::Client, instance)?;
        loop {
            let (request, bytes) = client.next_request()?;
            if matches!(
                request.action,
                Action::ReviewEnd { .. }
                    | Action::Edit(Edit {
                        change: Change::End { .. },
                        ..
                    })
            ) && !client.review_client()?
            {
                client.respond(request.call_id, Outcome::Refused(Refusal::Denied))?;
                continue;
            }
            let outcome = writer
                .execute(&mut peer, request.action, &bytes)
                .unwrap_or_else(Outcome::Refused);
            let uncertain = outcome == Outcome::Refused(Refusal::Unknown);
            client.respond(request.call_id, outcome)?;
            if uncertain {
                return Ok(());
            }
        }
    })
}
