//! KVM fixture. Only the private controller can issue offers or arm a cut.
//! Receipt and effect are a single object, never a promise about an external PTY.
mod catalog;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::HashMap,
    fs::{self, File},
    io::{self, BufRead, Read, Write},
    os::fd::AsRawFd,
    path::{Path, PathBuf},
    time::{Duration, Instant},
};

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
const TARGET: &str = "home/ridgeline/review#1";
const LIMIT: usize = 32;
#[derive(Serialize, Deserialize)]
struct Note {
    id: String,
    device: String,
    target: String,
    text: String,
    seq: usize,
}
struct Offer {
    proof: String,
    revision: usize,
    expires: Instant,
}
struct Store {
    root: PathBuf,
    db: Option<catalog::Catalog>,
    notes: Vec<Note>,
}

fn flush_volume(p: &Path) -> io::Result<()> {
    let fd = File::open(p)?;
    // Used only on a private scratch mount, not the workstation filesystem.
    if unsafe { libc::syncfs(fd.as_raw_fd()) } != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}
fn token() -> io::Result<String> {
    let mut bytes = [0; 16];
    File::open("/dev/urandom")?.read_exact(&mut bytes)?;
    Ok(hex::encode(bytes))
}
fn cut(at: &str, phase: &str) {
    if phase == at {
        println!("GX:cut");
        loop {
            std::thread::park()
        }
    }
}
impl Store {
    fn open(mode: &str) -> Result<Self> {
        let root = PathBuf::from(if mode == "full" { "/small" } else { "/state" });
        let db = match mode {
            "defra" => Some(catalog::Catalog::open(&root.join("notes"))?),
            "file" | "full" => None,
            _ => return Err("bad store".into()),
        };
        let mut notes: Vec<Note> = vec![];
        if let Some(db) = &db {
            if let Some((revision, payload)) = db.load()? {
                notes = serde_json::from_str(&payload)?;
                if revision != notes.len() as u64 {
                    return Err("inconsistent ledger".into());
                }
            }
        } else {
            for entry in fs::read_dir(&root)? {
                let path = entry?.path();
                if path.extension().is_some_and(|e| e == "note") {
                    let note: Note = serde_json::from_slice(&fs::read(&path)?)?;
                    if path.file_stem() != Some(note.id.as_ref()) {
                        return Err("invalid filename".into());
                    }
                    notes.push(note);
                }
            }
            notes.sort_unstable_by_key(|n| n.seq);
        }
        for (i, n) in notes.iter().enumerate() {
            if n.seq != i + 1 || n.target != TARGET || notes[..i].iter().any(|old| old.id == n.id) {
                return Err("invalid receipt chain".into());
            }
        }
        flush_volume(&root)?;
        Ok(Self { root, db, notes })
    }
    fn append(&mut self, note: Note, fault: &str) -> Result<Value> {
        let start = Instant::now();
        cut(fault, "before");
        let committed;
        if let Some(db) = &mut self.db {
            let base = self.notes.len() as u64;
            self.notes.push(note);
            db.save(base, &serde_json::to_string(&self.notes)?)?;
            committed = start.elapsed();
            cut(fault, "visible");
            flush_volume(&self.root)?;
        } else {
            let tmp = self.root.join("pending");
            // Only this serial owner accesses the directory. An orphan can
            // already be linked to an acknowledged note: never truncate it.
            match fs::remove_file(&tmp) {
                Err(e) if e.kind() != io::ErrorKind::NotFound => return Err(e.into()),
                _ => (),
            }
            let mut f = File::create_new(&tmp)?;
            f.write_all(&serde_json::to_vec(&note)?)?;
            f.sync_all()?;
            cut(fault, "staged");
            fs::hard_link(&tmp, self.root.join(format!("{}.note", note.id)))?;
            committed = start.elapsed();
            cut(fault, "visible");
            fs::remove_file(tmp)?;
            File::open(&self.root)?.sync_all()?;
            self.notes.push(note);
        }
        let durable = start.elapsed();
        cut(fault, "durable");
        Ok(
            json!({"result":"saved","seq":self.notes.len(),"commit_us":committed.as_micros(),"fenced_us":durable.as_micros()}),
        )
    }
}
fn main() -> Result<()> {
    if !Path::new("/gentrix-receipt-image").exists() {
        return Err("guest only".into());
    }
    let mut mode = String::new();
    println!("GX:boot");
    io::stdin().read_line(&mut mode)?;
    let mut store = Store::open(mode.trim())?;
    let mut offers = HashMap::<String, Offer>::new();
    println!("GX:ready");
    for input in io::stdin().lock().lines() {
        let msg: Value = serde_json::from_str(&input?)?;
        let field = |k: &str| msg[k].as_str().unwrap_or("");
        let device = field("device");
        let id = field("id");
        let n = store.notes.len();
        let prior = store
            .notes
            .iter()
            .find(|v| v.id == id && v.device == device);
        let op = field("op");
        let result = if field("target") != TARGET || device.is_empty() {
            json!({"result":"denied"})
        } else {
            match op {
                "audit" => json!({"count":n,"notes":store.notes}),
                "offer" => {
                    let lifetime = msg["ms"].as_u64().unwrap_or(90000).min(90000);
                    offers.insert(
                        device.into(),
                        Offer {
                            proof: token()?,
                            revision: n,
                            expires: Instant::now() + Duration::from_millis(lifetime),
                        },
                    );
                    json!({"result":"offered"})
                }
                "withdraw" => {
                    offers.remove(device);
                    json!({"result":"reader"})
                }
                "status" => match offers.get(device) {
                    Some(o) if o.revision == n && Instant::now() < o.expires => {
                        // Two editors may see the same permission but must
                        // never mistake one another's submission for their own.
                        json!({"result":"ready","proof":o.proof,"id":token()?})
                    }
                    _ => json!({"result":"reader"}),
                },
                "receipt" => match prior {
                    Some(note) => json!({"result":"saved","seq":note.seq}),
                    None => json!({"result":"unknown"}),
                },
                "send" => {
                    let text = field("note");
                    if let Some(note) = prior {
                        if text == note.text {
                            json!({"result":"saved","seq":note.seq})
                        } else {
                            json!({"result":"conflict"})
                        }
                    } else if n >= LIMIT
                        || id.len() != 32
                        || !id.bytes().all(|b| b.is_ascii_hexdigit())
                        || store.notes.iter().any(|note| note.id == id)
                        || text.trim().is_empty()
                        || text.len() > 640
                        || !offers.get(device).is_some_and(|o| {
                            o.proof == field("proof")
                                && o.revision == n
                                && Instant::now() < o.expires
                        })
                    {
                        json!({"result":"denied"})
                    } else {
                        offers.remove(device);
                        let note = Note {
                            id: id.into(),
                            device: device.into(),
                            target: TARGET.into(),
                            text: text.into(),
                            seq: n + 1,
                        };
                        match store.append(note, field("cut")) {
                            Ok(v) => v,
                            Err(e) => {
                                // Do not answer a receipt from uncommitted process memory.
                                eprintln!("append failed: {e}");
                                println!(
                                    "GX:{}",
                                    json!({"result":"unknown","errno":e.downcast_ref::<io::Error>().and_then(|e|e.raw_os_error())})
                                );
                                break;
                            }
                        }
                    }
                }
                _ => json!({"result":"denied"}),
            }
        };
        println!("GX:{result}");
    }
    Ok(())
}
