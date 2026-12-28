//! Private KVM experiment. Only the test controller can enroll, audit or inject faults.
mod auth;
mod catalog;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::{HashMap, HashSet},
    fs::{self, File},
    io::{self, BufRead, Read},
    os::fd::AsRawFd,
    path::Path,
    sync::{Barrier, Mutex},
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

const TARGET: &str = "home/ridgeline/review#1";
const LIMIT: usize = 64;
const RETRY_MS: u64 = 2000;
const RESERVE: u64 = 4 * 1024 * 1024;
type Result<T, E = Box<dyn std::error::Error>> = std::result::Result<T, E>;

#[derive(Serialize, Deserialize, PartialEq)]
struct Effect {
    reference: String,
    actor: String,
    target: String,
    base: usize,
    revision: usize,
    body: String,
    stamp: u64,
}

impl Effect {
    fn fixture(index: usize) -> Self {
        Self {
            reference: format!("{index:032x}"), actor: "a".repeat(64), target: TARGET.into(),
            base: index, revision: index + 1, body: "x".repeat(640), stamp: 1_800_000_000_000,
        }
    }
}

#[derive(Serialize, Deserialize)]
struct Document {
    #[serde(rename = "_docID")]
    id: String,
    #[serde(flatten)]
    note: Effect,
}

fn fence() -> Result<(), String> {
    let file = File::open("/state").map_err(|e| e.to_string())?;
    if unsafe { libc::syncfs(file.as_raw_fd()) } != 0 {
        return Err(io::Error::last_os_error().to_string());
    }
    Ok(())
}

fn token() -> Result<String> {
    let mut bytes = [0; 16];
    File::open("/dev/urandom")?.read_exact(&mut bytes)?;
    Ok(hex::encode(bytes))
}

fn cut(fault: &str, at: &str) {
    if fault == at {
        println!("GX:cut");
        loop { std::thread::park(); }
    }
}

fn space() -> (u64, u64, u64) {
    let mut stats = std::mem::MaybeUninit::uninit();
    assert_eq!(unsafe { libc::statvfs(c"/state".as_ptr(), stats.as_mut_ptr()) }, 0);
    let stats = unsafe { stats.assume_init() };
    (stats.f_bavail * stats.f_frsize, stats.f_frsize, stats.f_bfree * stats.f_frsize)
}

const PAD: &str = "/state/exhaust";
fn exhaust() -> Value {
    // Never follow a workstation path or fill anything except this disposable disk.
    assert!(fs::read_to_string("/proc/mounts").unwrap().lines()
        .any(|line| line.starts_with("/dev/vda /state ext4 ")));
    assert_eq!(fs::read_to_string("/sys/block/vda/size").unwrap().trim(), "393216");
    let file = File::create_new(PAD).unwrap();
    let (before, block, _) = space();
    let mut allocated = 0;
    for size in [1024 * 1024, block as i64] {
        loop {
            let rc = unsafe { libc::fallocate(file.as_raw_fd(), 0, allocated, size) };
            if rc != 0 {
                assert_eq!(io::Error::last_os_error().raw_os_error(), Some(libc::ENOSPC));
                break;
            }
            allocated += size;
        }
    }
    fence().unwrap();
    let (after, _, free) = space();
    json!({"before":before,"after":after,"free_including_reserved":free,
        "block":block,"allocated":allocated,"errno":libc::ENOSPC})
}

#[derive(Deserialize)]
struct Request {
    session: String,
    actor: String,
    target: String,
    verb: String,
    reference: String,
    base: usize,
    body: String,
    proof: String,
}

struct Authority {
    session: String,
    keys: HashMap<String, [u8; 32]>,
}

impl Authority {
    fn verify(&self, envelope: &Value) -> Option<Request> {
        let payload = envelope["payload"].as_str()?;
        let msg: Request = serde_json::from_str(payload).ok()?;
        let key = self.keys.get(&msg.actor)?;
        (msg.session == self.session && msg.target == TARGET
            && auth::verify(key, payload.as_bytes(), envelope["signature"].as_str()?)).then_some(msg)
    }
}

struct Grant {
    proof: String,
    base: usize,
    expires: Instant,
}

struct Owner {
    db: catalog::Ledger,
    docs: Vec<Document>,
    grants: HashMap<String, Grant>,
    gate: &'static str,
}

fn checkpoint(rows: &[Document], witness: &Value) -> &'static str {
    let mut refs = HashSet::new();
    if rows.len() > LIMIT || rows.iter().enumerate().any(|(index, doc)| {
        let n = &doc.note;
        n.revision != index + 1 || n.base != index || n.target != TARGET || !refs.insert(&n.reference)
    }) {
        return "invalid";
    }
    let Some(n) = witness["count"].as_u64().map(|i| i as usize) else { return "missing" };
    if n > rows.len() { return "behind"; }
    // Sorted JSON keys on both sides, including Defra's stable _docID.
    let hash = Sha256::digest(serde_json::to_vec(&json!(rows[..n])).unwrap());
    if witness["digest"] != hex::encode(hash) { return "fork"; }
    if n < rows.len() { return "ahead"; }
    "ready"
}

impl Owner {
    fn issue(&mut self, actor: &str, ms: u64) -> Result<Value> {
        if self.gate != "ready" { return Ok(json!({"result":"blocked"})); }
        let grant = Grant {
            proof: token()?, base: self.docs.len(),
            expires: Instant::now() + Duration::from_millis(ms.min(90_000)),
        };
        let response = json!({"base":grant.base,"proof":grant.proof});
        self.grants.insert(actor.into(), grant);
        Ok(response)
    }

    fn submit(&mut self, msg: Request, fault: &str) -> Value {
        if self.gate != "ready" { return json!({"result":"blocked"}); }
        let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_millis() as u64;
        let old = self.docs.iter().find(|d| d.note.reference == msg.reference);
        if msg.verb == "lookup" {
            return match old.filter(|d| d.note.actor == msg.actor) {
                Some(doc) => json!({"result":"saved","revision":doc.note.revision,"doc":doc.id,
                    "age_ms":now.saturating_sub(doc.note.stamp)}),
                None => json!({"result":"unknown"}),
            };
        }
        if msg.verb != "send" || msg.reference.len() != 32
            || !msg.reference.bytes().all(|c| c.is_ascii_hexdigit())
            || msg.body.trim().is_empty() || msg.body.len() > 640 {
            return json!({"result":"denied"});
        }
        if let Some(doc) = old {
            let n = &doc.note;
            if n.actor != msg.actor { return json!({"result":"denied"}); }
            if n.body != msg.body || n.base != msg.base { return json!({"result":"conflict"}); }
            if !now.checked_sub(n.stamp).is_some_and(|age| age < RETRY_MS) {
                return json!({"result":"check_only"});
            }
            return json!({"result":"duplicate","revision":n.revision,"doc":doc.id});
        }
        if msg.base != self.docs.len() { return json!({"result":"stale"}); }
        if !self.grants.get(&msg.actor).is_some_and(|g|
            g.proof == msg.proof && g.base == msg.base && Instant::now() < g.expires) {
            return json!({"result":"denied"});
        }
        if self.docs.len() == LIMIT { return json!({"result":"capacity"}); }
        if space().0 < RESERVE { return json!({"result":"pressure"}); }
        self.grants.remove(&msg.actor);
        let note = Effect {
            reference: msg.reference, actor: msg.actor, target: msg.target,
            base: msg.base, revision: msg.base + 1, body: msg.body, stamp: now,
        };
        // Force a race between the space check and the native transaction.
        let full = (fault == "fill").then(exhaust);
        let mut reply = match self.db.append(&note, fault) {
            Ok(doc) => {
                let r = json!({"result":"inserted","revision":doc.note.revision,"doc":doc.id});
                self.docs.push(doc);
                r
            }
            Err(e) => {
                self.gate = "uncertain";
                let nospace = e.contains("No space left") || e.contains("os error 28");
                json!({"result":"unknown","native_enospc":nospace,"stage":e.split(':').next()})
            }
        };
        if let Some(stats) = full { reply["volume"] = stats; }
        reply
    }
}

fn main() -> Result<()> {
    if !Path::new("/gentrix-receipt-image").exists() { return Err("guest only".into()); }
    let mut mode = String::new();
    println!("GX:boot");
    io::stdin().read_line(&mut mode)?;
    let mode = mode.trim();
    if mode == "pressure" && Path::new(PAD).exists() {
        fs::remove_file(PAD)?;
        fence()?;
    }
    let db = catalog::Ledger::open("/state/receipts")?;
    let docs = db.read()?;
    fence()?;
    let mut owner = Mutex::new(Owner {db, docs, grants:HashMap::new(), gate:"locked"});
    let mut auth = Authority {session:token()?, keys:HashMap::new()};
    println!("GX:ready");
    for line in io::stdin().lock().lines() {
        let m: Value = serde_json::from_str(&line?)?;
        let actor = m["actor"].as_str().unwrap_or("");
        let state = owner.get_mut().unwrap();
        let reply = match m["op"].as_str().unwrap() {
            "trust" if state.gate == "locked" => {
                for raw in m["keys"].as_array().unwrap() {
                    let mut key = [0; 32];
                    hex::decode_to_slice(raw.as_str().unwrap(), &mut key)?;
                    auth.keys.insert(hex::encode(Sha256::digest(key)), key);
                }
                state.gate = checkpoint(&state.docs, &m["witness"]);
                json!({"session":auth.session,"gate":state.gate,"capacity":LIMIT,"retry_ms":RETRY_MS,"reserve":RESERVE})
            }
            "audit" => json!({"rows":state.db.read()?}),
            "grant" if auth.keys.contains_key(actor) => state.issue(actor,m["ms"].as_u64().unwrap_or(90_000))?,
            "withdraw" | "revoke" => {
                state.grants.remove(actor);
                if m["op"] == "revoke" { auth.keys.remove(actor); }
                json!({"result":"removed"})
            }
            "fill" if mode == "pressure" => exhaust(),
            "release" if mode == "pressure" => {
                fs::remove_file(PAD)?;
                fence()?;
                json!({"free":space().0})
            }
            "submit" => {
                let fault = m["fault"].as_str().unwrap_or("");
                assert!(fault != "fill" || mode == "pressure");
                match auth.verify(&m["item"]) {
                    Some(msg) => state.submit(msg, fault),
                    None => json!({"result":"denied"}),
                }
            }
            "race" => {
                let items = m["items"].as_array().unwrap();
                let barrier = Barrier::new(items.len());
                let run = |item: &Value| {
                    let msg = auth.verify(item).unwrap();
                    barrier.wait();
                    owner.lock().unwrap().submit(msg, "")
                };
                let outcomes = std::thread::scope(|s| {
                    let threads: Vec<_> = items.iter().map(|item| s.spawn(|| run(item))).collect();
                    threads.into_iter().map(|t| t.join().unwrap()).collect::<Vec<_>>()
                });
                json!({"outcomes":outcomes})
            }
            "direct" if mode == "direct" => {
                let mut b = Effect::fixture(0);
                let name = m["case"].as_str().unwrap();
                match name {
                    "same" => (),
                    "restamped" => b.stamp += 1,
                    "changed" => b.body = "y".repeat(640),
                    "distinct" => b.reference = format!("{:032x}", 1),
                    _ => return Err("bad case".into()),
                }
                let db = catalog::Ledger::open(&format!("/state/{name}"))?;
                if m["write"] == true {
                    db.direct([Effect::fixture(0), b])?
                } else if let Some(index) = m["retry"].as_u64() {
                    // Negative control only: replay a losing transaction's stale
                    // mutation without first checking the winning record.
                    let loser = if index == 0 { Effect::fixture(0) } else { b };
                    let committed = db.append(&loser, "").is_ok();
                    json!({"committed":committed,"rows":db.read()?})
                } else {
                    json!({"rows":db.read()?})
                }
            }
            "paired" if mode == "paired" => catalog::paired(m["write"] == true)?,
            _ => json!({"result":"denied"}),
        };
        println!("GX:{reply}");
    }
    Ok(())
}
