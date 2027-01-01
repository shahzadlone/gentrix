//! One sealed snapshot, not a vault restore. Neither read operation opens the
//! collection. Only a separate approval can publish a new local snapshot.
use super::*;
use serde_json::Value;
use std::{
    fs::OpenOptions,
    os::unix::fs::{MetadataExt, OpenOptionsExt},
};

const NAME: &str = "gentrix-saved-text.json";
const LIMIT: u64 = 256 << 10;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct CopyFile {
    version: u8,
    header: Envelope,
    slot: String,
    record: Envelope,
}

pub(super) fn export(
    id: OperationId,
    folder: &str,
    approval: Option<String>,
) -> Result<Value, Refusal> {
    let mut record = storage(private::Record::output())?;
    let (header, protection) = unlock(&record)?.ok_or(Refusal::Missing)?;
    let mut absent = Refusal::Missing;
    for name in SLOTS {
        let Some((sealed, slot)) = read_slot(&mut record, &protection, name) else {
            // An intact sibling can still be copied out of a damaged collection.
            absent = Refusal::StorageBlocked;
            continue;
        };
        if slot.revision != id {
            continue;
        }
        let saved = slot.saved.ok_or(Refusal::Missing)?;
        // Bind approval to the exact original ciphertext and destination.
        // No decrypted text is passed to the file publisher or put on argv.
        let body = serde_json::to_vec(&CopyFile {
            version: 1,
            header,
            slot: name.into(),
            record: sealed,
        })
        .map_err(|_| Refusal::Invalid)?;
        if body.len() as u64 > LIMIT {
            return Err(Refusal::Exhausted);
        }
        let mut reply = private_copy::publish(
            folder,
            approval.as_deref(),
            &body,
            NAME,
            b"gentrix.output.export.v1\0",
        )?;
        reply["id"] = json!(id);
        reply["savedUnixMs"] = json!(saved.saved_unix_ms);
        reply["cut"] = json!(saved.text.cut);
        return Ok(reply);
    }
    Err(absent)
}

struct Checked {
    id: OperationId,
    saved: Saved,
    bytes: usize,
    review: String,
}

fn check(path: &str, approval: Option<&str>) -> Result<Checked, Refusal> {
    let file = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
        .map_err(|_| Refusal::Denied)?;
    let meta = storage(file.metadata())?;
    // SAFETY: geteuid has no preconditions.
    if !meta.is_file()
        || meta.uid() != unsafe { libc::geteuid() }
        || meta.mode() & 0o077 != 0
        || meta.nlink() != 1
    {
        return Err(Refusal::Denied);
    }
    if meta.len() > LIMIT {
        return Err(Refusal::Exhausted);
    }
    let mut body = Vec::with_capacity(meta.len() as usize);
    storage(file.take(LIMIT + 1).read_to_end(&mut body))?;
    if body.len() as u64 != meta.len() {
        return Err(Refusal::Stale);
    }
    let mut hash = Sha256::new();
    hash.update(b"gentrix.output.read-copy.v1\0");
    serde_json::to_writer(&mut hash, &(path, meta.dev(), meta.ino()))
        .map_err(|_| Refusal::Invalid)?;
    hash.update(&body);
    let review = format!("{:x}", hash.finalize());
    if approval.is_some_and(|token| token != review) {
        return Err(Refusal::Stale);
    }
    let copy: CopyFile = serde_json::from_slice(&body).map_err(|_| Refusal::Invalid)?;
    if copy.version != 1 {
        return Err(Refusal::Unsupported);
    }
    if !SLOTS.contains(&copy.slot.as_str()) {
        return Err(Refusal::Invalid);
    }
    let protection = Protection::unlock(&copy.header)?;
    let slot: Slot = protection.open(&copy.slot, &copy.record)?;
    Ok(Checked {
        id: slot.revision,
        saved: slot.saved.ok_or(Refusal::Missing)?,
        bytes: body.len(),
        review,
    })
}

pub(super) fn inspect(path: &str, approval: Option<String>) -> Result<Value, Refusal> {
    let Checked {
        id,
        saved,
        bytes,
        review,
    } = check(path, approval.as_deref())?;
    if approval.is_some() {
        Ok(json!({"id":id,"savedUnixMs":saved.saved_unix_ms,"text":saved.text}))
    } else {
        let mut entry = saved.entry(id);
        entry["bytes"] = json!(bytes);
        entry["review"] = json!(review);
        Ok(entry)
    }
}

pub(super) fn restore(path: &str, save: bool, approval: String) -> Result<Value, Refusal> {
    // The first approval binds the user's check to this exact file. The
    // second also binds the collection, all slot revisions and this action.
    let Checked {
        id,
        mut saved,
        review: file,
        ..
    } = check(path, (!save).then_some(approval.as_str()))?;
    let mut archive = Archive::load()?;
    // Publication owns staging names in the vault directory. A restore
    // source must be separate, including through aliases of that directory.
    let parent = std::path::Path::new(path)
        .parent()
        .ok_or(Refusal::Invalid)?;
    let directory = storage(std::fs::metadata(if parent.as_os_str().is_empty() {
        std::path::Path::new(".")
    } else {
        parent
    }))?;
    if (directory.dev(), directory.ino()) == storage(archive.record.identity())? {
        return Err(Refusal::Denied);
    }
    archive.complete()?;
    let original = saved.original(id);
    for slot in archive.slots.iter().flatten() {
        if let Some(prior) = &slot.saved
            && prior.original(slot.revision) == original
        {
            return Err(Refusal::Conflict);
        }
    }
    let index = archive.free()?;
    let review = archive.review("restore", &(id, original, file))?;
    if !save {
        return Ok(
            json!({"source":id,"original":original,"savedUnixMs":saved.saved_unix_ms,
            "cut":saved.text.cut,"first":archive.protection.is_none(),"review":review}),
        );
    }
    if approval != review {
        return Err(Refusal::Stale);
    }
    let receipt = Restore {
        source: id,
        original,
        restored_unix_ms: now_ms()?,
    };
    saved.restored = Some(receipt);
    let revision = archive.write(index, Some(saved))?;
    // Read back and authenticate the newly published slot under the same
    // collection lock. A failed read is not permission to restore again.
    let protection = archive.protection.as_ref().ok_or(Refusal::Unknown)?;
    let (_, slot) =
        read_slot(&mut archive.record, protection, SLOTS[index]).ok_or(Refusal::Unknown)?;
    let restored = slot
        .saved
        .filter(|s| slot.revision == revision && s.restored == Some(receipt))
        .ok_or(Refusal::Unknown)?;
    Ok(restored.entry(revision))
}
