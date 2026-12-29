//! Local coordinator. Only allocation decisions touch the catalog. An attached
//! view uses its own keeper stream and cannot be queued behind a database write.
use gentrix_catalog::Catalog;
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
    Reserve(Launch),
    Inspect(OperationId),
    Publish(OperationId, String, Outcome),
}
enum Decision {
    Dispatch(Launch, String),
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
        match result {
            Outcome::Opened(t) if t.instance == instance => (),
            Outcome::Refused(Refusal::Cancelled | Refusal::LaunchFailed) => (),
            _ => return Err(io::ErrorKind::InvalidData.into()),
        }
        Ok(Decision::Known(result))
    } else {
        Ok(Decision::Reconcile(operation, record.intent))
    }
}
fn transact(db: &mut Catalog, instance: Instance, tx: Transaction) -> io::Result<Decision> {
    match tx {
        Transaction::Reserve(launch) => {
            let intent = Intent {
                version: VERSION,
                instance,
                digest: digest(&launch),
            };
            let json = serde_json::to_string(&intent)?;
            match db.reserve(&launch.operation.to_string(), &json) {
                Ok(true) => Ok(Decision::Dispatch(launch, json)),
                Ok(false) => lookup(db, instance, launch.operation, Some(&intent)),
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {
                    Ok(Decision::Known(Outcome::Refused(Refusal::Conflict)))
                }
                Err(e) => Err(e),
            }
        }
        Transaction::Inspect(op) => lookup(db, instance, op, None),
        Transaction::Publish(operation, intent, outcome) => {
            db.publish(
                &operation.to_string(),
                &intent,
                &serde_json::to_string(&outcome)?,
            )?;
            Ok(Decision::Known(outcome))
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
                let mut db = match Catalog::open(&dir.join("catalog")) {
                    Ok(db) => db,
                    Err(e) => {
                        let _ = ready.send(Err(e));
                        return;
                    }
                };
                let _ = ready.send(Ok(()));
                for work in receiver {
                    let _ = work.reply.send(transact(&mut db, instance, work.txn));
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
        let txn = match action {
            Action::Open(launch) => {
                launch.validate()?;
                if launch.instance != peer.instance {
                    return Err(Refusal::Stale);
                }
                Transaction::Reserve(launch)
            }
            Action::Inspect { operation } => Transaction::Inspect(operation),
            _ => return call(peer, action, bytes),
        };
        let (op, intent, outcome) = match self.apply(txn)? {
            Decision::Known(outcome) => return Ok(outcome),
            Decision::Dispatch(launch, intent) => (
                launch.operation,
                intent,
                call(peer, Action::Open(launch), &[])?,
            ),
            Decision::Reconcile(operation, intent) => {
                // Absence after intent is not permission to launch a second process.
                let outcome = call(peer, Action::Inspect { operation }, &[])?;
                if outcome == Outcome::Refused(Refusal::Missing) {
                    return Err(Refusal::Unknown);
                }
                (operation, intent, outcome)
            }
        };
        if !matches!(
            outcome,
            Outcome::Opened(_) | Outcome::Refused(Refusal::LaunchFailed | Refusal::Cancelled)
        ) {
            return Ok(outcome);
        }
        match self
            .apply(Transaction::Publish(op, intent, outcome))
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
