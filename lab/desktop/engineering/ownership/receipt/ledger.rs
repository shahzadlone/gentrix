
// Appended after the unmodified workbench adapter in the scratch crate.
use crate::{Document, Effect, cut, fence};
use serde_json::{Value, json};
use std::{sync::mpsc, thread, time::Instant};

pub struct Ledger(defra::Node);

#[derive(Deserialize)]
struct ReceiptRows {
    #[serde(rename = "Receipt", alias = "add_Receipt")]
    receipts: Vec<Document>,
}

#[derive(Deserialize)]
struct ReceiptResponse {
    data: Option<ReceiptRows>,
    errors: Option<Vec<Value>>,
}

impl defra::Transaction<'_> {
    fn receipts(&self, query: &CStr, variables: Option<&CStr>) -> Result<Vec<Document>, String> {
        let response: ReceiptResponse = self.request(query, variables)?;
        if let Some(errors) = response.errors.filter(|e| !e.is_empty()) {
            return Err(format!("native request: {}", errors[0]));
        }
        Ok(response.data.ok_or("missing receipt response")?.receipts)
    }

    fn scan(&self) -> Result<Vec<Document>, String> {
        // The extra row makes an over-capacity store distinguishable from a full one.
        let mut rows = self.receipts(c"{ Receipt(limit: 65) {
            _docID reference actor target base revision body stamp
        } }", None)?;
        rows.sort_unstable_by_key(|doc| doc.note.revision);
        Ok(rows)
    }

    fn insert(&self, note: &Effect) -> Result<Document, String> {
        let vars = CString::new(serde_json::to_vec(note).map_err(|e| e.to_string())?)
            .map_err(|e| e.to_string())?;
        let mut rows = self.receipts(c"mutation(
            $reference: String!, $actor: String!, $target: String!,
            $base: Int!, $revision: Int!, $body: String!, $stamp: Int!
        ) { add_Receipt(input: {
            reference: $reference, actor: $actor, target: $target,
            base: $base, revision: $revision, body: $body, stamp: $stamp
        }) { _docID reference actor target base revision body stamp } }", Some(&vars))?;
        if rows.len() != 1 || rows[0].id.is_empty() || rows[0].note != *note {
            return Err("unexpected receipt echo".into());
        }
        Ok(rows.pop().unwrap())
    }
}

impl Ledger {
    pub fn open(path: &str) -> Result<Self, String> {
        std::fs::create_dir_all(path).map_err(|e| e.to_string())?;
        let node = defra::Node::open(&CString::new(path).unwrap())?;
        match node.collections::<Vec<Collection>>()?.as_slice() {
            [] => node.add_schema(c"type Receipt {
                reference: String actor: String target: String base: Int
                revision: Int body: String stamp: Int
            }")?,
            [c] if c.name == "Receipt" => (),
            _ => return Err("not a receipt store".into()),
        }
        Ok(Self(node))
    }

    pub fn read(&self) -> Result<Vec<Document>, String> {
        let tx = self.0.begin(true)?;
        let rows = tx.scan()?;
        tx.rollback()?;
        Ok(rows)
    }

    pub fn append(&self, note: &Effect, fault: &str) -> Result<Document, String> {
        let tx = self.0.begin(false).map_err(|e| format!("begin: {e}"))?;
        let doc = tx.insert(note).map_err(|e| format!("insert: {e}"))?;
        cut(fault, "staged");
        tx.commit().map_err(|e| format!("commit: {e}"))?;
        cut(fault, "commit");
        fence().map_err(|e| format!("fence: {e}"))?;
        cut(fault, "fence");
        Ok(doc)
    }

    // Disposable negative control: no admission mutex, no uniqueness promise.
    // Both threads must reach the read before either tries to append. A timeout
    // is a failed rendezvous, never counted as overlapping transactions.
    pub fn direct(&self, notes: [Effect; 2]) -> Result<Value, String> {
        let (a_tx, a_rx) = mpsc::channel();
        let (b_tx, b_rx) = mpsc::channel();
        let worker = |note, tx: mpsc::Sender<()>, rx: mpsc::Receiver<()>| {
            let db = self.0.begin(false)?;
            let observed = db.scan()?.len();
            tx.send(()).map_err(|e| e.to_string())?;
            rx.recv_timeout(std::time::Duration::from_secs(2)).map_err(|e| e.to_string())?;
            let (result, error) = match db.insert(&note) {
                Err(e) => ("insert error", Some(e)),
                Ok(_) => match db.commit() {
                    Ok(()) => ("committed", None),
                    Err(e) => ("commit error", Some(e)),
                },
            };
            Ok::<_, String>(json!({"observed":observed, "result":result, "error":error}))
        };
        let [a, b] = notes;
        let outcomes = thread::scope(|scope| {
            let left = scope.spawn(|| worker(a, a_tx, b_rx));
            let right = worker(b, b_tx, a_rx);
            [left.join().unwrap(), right]
        });
        fence()?;
        let [left, right] = outcomes;
        Ok(json!({"outcomes": [left?, right?], "rows": self.read()?}))
    }
}

// The original list adapter and the new table receive the same serialized fields.
// Alternate which is first at each revision; each transaction gets its own fence.
pub fn paired(write: bool) -> Result<Value, String> {
    let mut list = Catalog::open(Path::new("/state/list"))?;
    let ledger = Ledger::open("/state/docs")?;
    let mut notes = Vec::new();
    let mut samples = Vec::new();
    fence()?;
    for i in 0..32 {
        notes.push(Effect::fixture(i));
        if !write { continue; }
        let mut sample = json!({});
        for kind in if i % 2 == 0 { ["list", "docs"] } else { ["docs", "list"] } {
            let start = Instant::now();
            if kind == "list" {
                list.save(i as u64, &serde_json::to_string(&notes).unwrap())?;
                fence()?;
            } else {
                ledger.append(&notes[i], "")?;
            }
            sample[kind] = json!(start.elapsed().as_micros());
        }
        sample["list_bytes"] = json!(serde_json::to_vec(&notes).unwrap().len());
        sample["docs_bytes"] = json!(serde_json::to_vec(&notes[i]).unwrap().len());
        samples.push(sample);
    }
    let (revision, payload) = list.load()?.ok_or("list disappeared")?;
    let rows = ledger.read()?;
    if revision != 32 || payload != serde_json::to_string(&notes).unwrap()
        || !rows.iter().map(|row| &row.note).eq(notes.iter()) {
        return Err("paired note audit failed".into());
    }
    Ok(json!({"samples":samples, "list_count":revision, "docs_count":rows.len()}))
}
