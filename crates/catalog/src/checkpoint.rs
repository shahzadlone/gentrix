//! Immutable redacted layout snapshots, not an operation log or freshness proof.
//! The caller holds the catalog writer lock and owns the closed layout schema.

use super::payload;
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs::{self, DirBuilder, File, Metadata, OpenOptions};
use std::io::{self, Error, ErrorKind, Read, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const MAX_JSON: usize = 512 * 1024;
const SEAL_BYTES: usize = 8 + 32;
// A third generation can exist between preparing a publication and pruning.
const MAX_GENERATIONS: usize = 3;

#[derive(Debug, PartialEq, Eq)]
pub struct Generation {
    pub serial: u64,
    pub saved_unix_ms: u64,
    pub json: String,
    /// A newer generation was present but incomplete or damaged.
    pub fallback: bool,
}

pub struct Store {
    directory: File,
    root: PathBuf,
}

#[derive(Default)]
struct Parts {
    layout: Option<File>,
    seal: Option<File>,
    staged: bool,
}

type Inventory = BTreeMap<u64, Parts>;

fn invalid() -> Error {
    Error::new(ErrorKind::InvalidData, "invalid layout checkpoint store")
}

fn private(meta: &Metadata, required: u32) -> io::Result<()> {
    // geteuid has no preconditions. Do not repair permissions on existing data.
    if meta.uid() != unsafe { libc::geteuid() } || meta.mode() & (required | 0o077) != required {
        return Err(Error::new(
            ErrorKind::PermissionDenied,
            "checkpoint storage must be private and readable",
        ));
    }
    Ok(())
}

// The schema is in both filenames. Bind the date and generation to the exact
// payload, so neither a swapped seal nor an edited timestamp can pass as valid.
fn seal(serial: u64, saved: u64, json: &[u8]) -> [u8; SEAL_BYTES] {
    let digest = Sha256::new()
        .chain_update(b"gentrix-checkpoint-v1")
        .chain_update(serial.to_be_bytes())
        .chain_update(saved.to_be_bytes())
        .chain_update(json)
        .finalize();
    let mut bytes = [0; SEAL_BYTES];
    bytes[..8].copy_from_slice(&saved.to_be_bytes());
    bytes[8..].copy_from_slice(&digest);
    bytes
}

fn latest(inventory: &Inventory) -> io::Result<Option<Generation>> {
    let Some((&newest, _)) = inventory.last_key_value() else {
        return Ok(None);
    };
    for (&serial, parts) in inventory.iter().rev() {
        let (Some(layout), Some(mut commit)) = (parts.layout.as_ref(), parts.seal.as_ref()) else {
            continue;
        };
        if commit.metadata()?.len() != SEAL_BYTES as u64 {
            continue;
        }
        let mut bytes = [0; SEAL_BYTES];
        commit.read_exact(&mut bytes)?;
        let saved_unix_ms = u64::from_be_bytes(bytes[..8].try_into().unwrap());
        let mut data = Vec::with_capacity(layout.metadata()?.len().min(MAX_JSON as u64) as usize);
        layout.take(MAX_JSON as u64 + 1).read_to_end(&mut data)?;
        if data.len() > MAX_JSON {
            return Err(invalid());
        }
        if seal(serial, saved_unix_ms, &data) != bytes {
            continue;
        }
        let json = String::from_utf8(data).map_err(|_| invalid())?;
        payload::validate_object(&json, MAX_JSON).map_err(|_| invalid())?;
        return Ok(Some(Generation {
            serial,
            saved_unix_ms,
            json,
            fallback: serial != newest,
        }));
    }
    // Even an interrupted first publication is evidence of prior state.
    Err(invalid())
}

impl Store {
    /// Open a dedicated private directory, creating only the final component.
    pub fn open(dir: &Path) -> io::Result<Self> {
        let created = match DirBuilder::new().mode(0o700).create(dir) {
            Ok(()) => true,
            Err(e) if e.kind() == ErrorKind::AlreadyExists => false,
            Err(e) => return Err(e),
        };
        let directory = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_DIRECTORY)
            .open(dir)?;
        private(&directory.metadata()?, 0o500)?;
        let root = PathBuf::from(format!("/proc/self/fd/{}", directory.as_raw_fd()));
        if created {
            File::open(root.join(".."))?.sync_all()?;
        }
        Ok(Self { directory, root })
    }

    // Inspect even the unselected files. A permission failure, oversized blob
    // or unrecognized version is not a torn write and must not enable pruning.
    fn inventory(&self) -> io::Result<Inventory> {
        private(&self.directory.metadata()?, 0o500)?;
        let mut inventory = Inventory::new();
        for entry in fs::read_dir(&self.root)? {
            let entry = entry?;
            let name = entry.file_name();
            let (number, part) = name
                .to_str()
                .and_then(|s| s.strip_prefix("v1-"))
                .and_then(|s| s.split_once('.'))
                .ok_or_else(invalid)?;
            if !matches!(number.as_bytes().first(), Some(b'1'..=b'9')) {
                return Err(invalid());
            }
            let serial = number.parse::<u64>().map_err(|_| invalid())?;
            if inventory.len() == MAX_GENERATIONS && !inventory.contains_key(&serial) {
                return Err(invalid());
            }
            let parts = inventory.entry(serial).or_default();
            if !entry.file_type()?.is_file() {
                return Err(invalid());
            }
            let file = OpenOptions::new()
                .read(true)
                .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
                .open(entry.path())?;
            let meta = file.metadata()?;
            private(&meta, 0o400)?;
            let limit = if part == "json" { MAX_JSON } else { SEAL_BYTES };
            if !meta.is_file() || meta.nlink() != 1 || meta.len() > limit as u64 {
                return Err(invalid());
            }
            match part {
                "json" => parts.layout = Some(file),
                "seal" if !parts.staged => parts.seal = Some(file),
                "stage" if parts.seal.is_none() => parts.staged = true,
                _ => return Err(invalid()),
            }
        }
        Ok(inventory)
    }

    /// Only a completely empty directory returns `None`.
    pub fn load(&self) -> io::Result<Option<Generation>> {
        latest(&self.inventory()?)
    }

    fn write_new(name: &Path, bytes: &[u8]) -> io::Result<()> {
        let mut file = OpenOptions::new()
            .create_new(true)
            .write(true)
            .mode(0o600)
            .open(name)?;
        file.write_all(bytes)?;
        file.sync_all()
    }

    fn remove(&self, serial: u64, parts: &Parts) -> io::Result<()> {
        for (part, present) in [
            ("seal", parts.seal.is_some()),
            ("stage", parts.staged),
            ("json", parts.layout.is_some()),
        ] {
            if present {
                fs::remove_file(self.root.join(format!("v1-{serial}.{part}")))?;
            }
        }
        Ok(())
    }

    /// Publish only a redacted layout object. An interrupted publication never
    /// replaces the last readable generation or makes a staged seal authoritative.
    pub fn publish(&mut self, json: &str) -> io::Result<Generation> {
        payload::validate_object(json, MAX_JSON)?;
        let mut inventory = self.inventory()?;
        let prior = latest(&inventory)?.map(|g| g.serial);
        let serial = inventory
            .last_key_value()
            .map_or(0, |(&n, _)| n)
            .checked_add(1)
            .ok_or_else(invalid)?;
        let saved_unix_ms = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_err(Error::other)?
            .as_millis()
            .try_into()
            .map_err(Error::other)?;

        // Finish interrupted garbage collection before reserving a third slot.
        if inventory.len() == MAX_GENERATIONS {
            let (&old, parts) = inventory.iter().find(|&(&n, _)| Some(n) != prior).unwrap();
            self.remove(old, parts)?;
            inventory.remove(&old);
            self.directory.sync_all()?;
        }

        // A layout is unpublished until the matching seal is atomically named.
        let layout = self.root.join(format!("v1-{serial}.json"));
        let stage = layout.with_extension("stage");
        Self::write_new(&layout, json.as_bytes())?;
        Self::write_new(&stage, &seal(serial, saved_unix_ms, json.as_bytes()))?;
        self.directory.sync_all()?;
        fs::rename(stage, layout.with_extension("seal"))?;
        self.directory.sync_all()?;

        for (&old, parts) in &inventory {
            if Some(old) != prior {
                self.remove(old, parts)?;
                self.directory.sync_all()?;
            }
        }
        Ok(Generation {
            serial,
            saved_unix_ms,
            json: json.to_owned(),
            fallback: false,
        })
    }
}
