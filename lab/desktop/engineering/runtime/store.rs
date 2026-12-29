//! Bounded lab head. DefraDB CAS plus a separately fsynced local witness.
//! A mismatched prefix stops startup; neither file can prove whole-disk freshness.
use crate::{Result, catalog::Catalog};
use openssl::{
    pkey::{PKey, Private},
    sign::{Signer, Verifier},
};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{
    fs::{self, File},
    io::Write,
    path::{Path, PathBuf},
};

#[derive(Serialize, Deserialize, Clone)]
pub struct Tab {
    pub id: usize,
    pub title: String,
    pub panes: Vec<usize>,
    pub parked: bool,
}
// One durable ticket per appended PTY. Zero means create a tab; a positive
// target is the original tab to split. Slots are never reused in this lab.
#[derive(Serialize, Deserialize)]
pub struct Allocation {
    pub ticket: String,
    pub target: usize,
}
#[derive(Serialize, Deserialize)]
pub struct Head {
    pub allocations: Vec<Allocation>,
    pub allocating: bool,
    pub epoch: String,
    // A cold shell restart must not rebind a historical grant to that shell.
    pub decision_epoch: String,
    pub active: usize,
    pub tabs: Vec<Tab>,
    pub session: String,
    pub reviewing: bool,
    pub events: Vec<Value>,
}
impl Head {
    pub fn new(epoch: String, session: String) -> Self {
        let title = if session.is_empty() {
            "Terminal"
        } else {
            "Review"
        }
        .into();
        Self {
            decision_epoch: epoch.clone(),
            allocations: Vec::new(),
            allocating: false,
            epoch,
            session,
            reviewing: false,
            active: 1,
            tabs: vec![Tab {
                id: 1,
                title,
                panes: vec![0],
                parked: false,
            }],
            events: vec![],
        }
    }
    pub fn pane_count(&self) -> usize {
        self.tabs.iter().map(|tab| tab.panes.len()).sum()
    }
    pub fn active(&self) -> Option<&Tab> {
        self.tabs.iter().find(|t| t.id == self.active && !t.parked)
    }
}

pub struct Store {
    root: PathBuf,
    node: Catalog,
    key: PKey<Private>,
    revision: u64,
}
fn sync_tree(dir: &Path) -> std::io::Result<()> {
    for entry in fs::read_dir(dir)? {
        let item = entry?;
        if item.file_type()?.is_dir() {
            sync_tree(&item.path())?;
        } else if item.file_type()?.is_file() {
            File::open(item.path())?.sync_all()?;
        }
    }
    File::open(dir)?.sync_all()
}
impl Store {
    pub fn open(root: &Path, init: bool) -> Result<(Self, Option<Head>)> {
        let path = root.join("catalog");
        let pem = root.join("service.pem");
        if !init && !path.is_dir() {
            return Err("missing catalog".into());
        }
        let node = Catalog::open(&path)?;
        let key = if init {
            let key = PKey::generate_ed25519()?;
            let mut f = File::create_new(&pem)?;
            f.write_all(&key.private_key_to_pem_pkcs8()?)?;
            f.sync_all()?;
            key
        } else {
            PKey::private_key_from_pem(&fs::read(pem)?)?
        };
        let mut db = Self {
            root: root.to_path_buf(),
            node,
            key,
            revision: 0,
        };
        let head = match db.node.load()? {
            None if init => None,
            Some((revision, payload)) if !init => {
                let message = db.message(revision, &payload);
                let valid = |file| -> Result<bool> {
                    let sig = fs::read(root.join(file))?;
                    Ok(Verifier::new_without_digest(&db.key)?.verify_oneshot(&sig, &message)?)
                };
                if !valid("witness")? {
                    // A committed CAS can outlive the publisher. Never accept
                    // the staged witness unless it covers exactly the readback.
                    if !valid("witness.next")? {
                        return Err("checkpoint mismatch; inspect before reopening".into());
                    }
                    sync_tree(&path)?;
                    db.publish()?;
                }
                db.revision = revision;
                Some(serde_json::from_str(&payload)?)
            }
            _ => return Err("unexpected catalog state".into()),
        };
        Ok((db, head))
    }
    fn message(&self, revision: u64, payload: &str) -> Vec<u8> {
        format!(
            "{}:{revision}:{payload}",
            self.root.file_name().unwrap().to_string_lossy()
        )
        .into_bytes()
    }
    fn publish(&self) -> Result<()> {
        fs::rename(self.root.join("witness.next"), self.root.join("witness"))?;
        File::open(&self.root)?.sync_all()?;
        Ok(())
    }
    pub fn save(&mut self, head: &Head) -> Result<()> {
        let payload = serde_json::to_string(head)?;
        let revision = self.revision + 1;
        let sig = Signer::new_without_digest(&self.key)?
            .sign_oneshot_to_vec(&self.message(revision, &payload))?;
        let mut f = File::create(self.root.join("witness.next"))?;
        f.write_all(&sig)?;
        f.sync_all()?;
        File::open(&self.root)?.sync_all()?;
        if head.allocating {
            crate::decisions::cut("staged");
        }
        if self.node.save(self.revision, &payload)? != revision {
            return Err("unexpected catalog revision".into());
        }
        sync_tree(&self.root.join("catalog"))?;
        if head.allocating {
            crate::decisions::cut("catalog");
        }
        if !self
            .node
            .load()?
            .is_some_and(|(r, body)| r == revision && body == payload)
        {
            return Err("catalog readback mismatch".into());
        }
        self.publish()?;
        self.revision = revision;
        Ok(())
    }
}
