//! Explicit, device-only terminal text. No hook in launch, attach or shutdown.
mod capture;
mod copy;
mod protection;

use super::*;
use capture::Text;
use protection::{Envelope, Protection};
use serde::{Deserialize, Serialize};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::time::{SystemTime, UNIX_EPOCH};

const SLOTS: [&str; 8] = [
    "text-1", "text-2", "text-3", "text-4", "text-5", "text-6", "text-7", "text-8",
];

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Saved {
    saved_unix_ms: Revision,
    text: Text,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Slot {
    revision: OperationId,
    saved: Option<Saved>,
}

struct Archive {
    record: private::Record,
    protection: Option<Protection>,
    // None = unreadable, not a free slot. Even an explicitly discarded
    // slot has an authenticated revision so old reviews stay invalid.
    slots: Vec<Option<Slot>>,
}

fn storage<T>(r: io::Result<T>) -> Result<T, Refusal> {
    r.map_err(|_| Refusal::StorageBlocked)
}

fn revision() -> Result<OperationId, Refusal> {
    Client::operation_id().map_err(|_| Refusal::Offline)
}

fn unlock(record: &private::Record) -> Result<Option<(Envelope, Protection)>, Refusal> {
    let Some(header) = storage(record.read::<Envelope>())? else {
        return if storage(record.is_empty())? {
            Ok(None)
        } else {
            Err(Refusal::StorageBlocked)
        };
    };
    let protection = Protection::unlock(&header)?;
    Ok(Some((header, protection)))
}

fn read_slot(
    record: &mut private::Record,
    protection: &Protection,
    name: &'static str,
) -> Option<(Envelope, Slot)> {
    record.select(name);
    let sealed = record.read::<Envelope>().ok()??;
    let slot = protection.open(name, &sealed).ok()?;
    Some((sealed, slot))
}

impl Archive {
    fn load() -> Result<Self, Refusal> {
        let mut record = storage(private::Record::output())?;
        let Some((_, protection)) = unlock(&record)? else {
            return Ok(Self {
                record,
                protection: None,
                slots: Vec::new(),
            });
        };
        let slots = SLOTS
            .into_iter()
            .map(|name| read_slot(&mut record, &protection, name).map(|(_, slot)| slot))
            .collect();
        Ok(Self {
            record,
            protection: Some(protection),
            slots,
        })
    }

    fn complete(&self) -> Result<(), Refusal> {
        if self.slots.iter().any(Option::is_none) {
            return Err(Refusal::StorageBlocked);
        }
        Ok(())
    }

    fn free(&self) -> Result<usize, Refusal> {
        self.complete()?;
        if self.protection.is_none() {
            return Ok(0);
        }
        self.slots
            .iter()
            .position(|s| s.as_ref().is_some_and(|s| s.saved.is_none()))
            .ok_or(Refusal::Exhausted)
    }

    fn find(&self, id: OperationId) -> Result<(usize, &Saved), Refusal> {
        for (index, slot) in self.slots.iter().enumerate() {
            if let Some(Slot {
                revision,
                saved: Some(saved),
            }) = slot
                && *revision == id
            {
                return Ok((index, saved));
            }
        }
        self.complete()?;
        Err(Refusal::Missing)
    }

    fn review(&self, action: &str, data: &impl Serialize) -> Result<String, Refusal> {
        self.complete()?;
        let mut hash = Sha256::new();
        hash.update(b"gentrix.output.review.v1\0");
        let device = storage(self.record.identity())?;
        let key = self.protection.as_ref().map(|p| p.id);
        let revisions: Vec<_> = self.slots.iter().flatten().map(|s| s.revision).collect();
        serde_json::to_writer(&mut hash, &(action, device, key, revisions, data))
            .map_err(|_| Refusal::Invalid)?;
        Ok(format!("{:x}", hash.finalize()))
    }

    fn write(&mut self, index: usize, saved: Option<Saved>) -> Result<OperationId, Refusal> {
        let protection = if let Some(protection) = &self.protection {
            protection
        } else {
            // Establish the complete set before publishing its header. A
            // partial initialization contains no terminal text and cannot
            // be mistaken for a blank archive after a crash.
            let protection = Protection::create()?;
            for name in SLOTS {
                self.record.select(name);
                let empty = Slot {
                    revision: revision()?,
                    saved: None,
                };
                storage(self.record.publish(&protection.seal(name, &empty)?))?;
            }
            self.record.select("vault");
            storage(
                self.record
                    .publish(&protection.seal("vault", &protection.id)?),
            )?;
            self.protection.insert(protection)
        };
        let name = SLOTS[index];
        let value = Slot {
            revision: revision()?,
            saved,
        };
        self.record.select(name);
        storage(self.record.publish(&protection.seal(name, &value)?))?;
        Ok(value.revision)
    }
}

fn approval() -> Result<String, Refusal> {
    let mut value = String::new();
    io::stdin()
        .take(66)
        .read_to_string(&mut value)
        .map_err(|_| Refusal::Invalid)?;
    if value.ends_with('\n') {
        value.pop();
    }
    if value.len() != 64 || !value.bytes().all(|c| c.is_ascii_hexdigit()) {
        return Err(Refusal::Invalid);
    }
    Ok(value)
}

fn execute(args: &[String]) -> Result<serde_json::Value, Refusal> {
    match args {
        [group, verb, id, folder]
            if group == "export" && matches!(verb.as_str(), "review" | "save") =>
        {
            let id = id.parse().map_err(|_| Refusal::Invalid)?;
            copy::export(id, folder, (verb == "save").then(approval).transpose()?)
        }
        [verb, file] if matches!(verb.as_str(), "check-copy" | "read-copy") => {
            copy::inspect(file, (verb == "read-copy").then(approval).transpose()?)
        }
        [verb, task, flag, exact]
            if matches!(verb.as_str(), "review" | "save") && flag == "--target" =>
        {
            let Selector::Task(task) = selector(task, false).map_err(|_| Refusal::Invalid)? else {
                return Err(Refusal::Invalid);
            };
            let target = serde_json::from_str(exact).map_err(|_| Refusal::Invalid)?;
            let approval = (verb == "save").then(approval).transpose()?;
            let mut archive = Archive::load()?;
            let index = archive.free()?;
            let text = capture::capture(task, target)?;
            let review = archive.review("save", &text)?;
            let Some(approval) = approval else {
                return Ok(
                    json!({"review": review, "text": text, "first":archive.protection.is_none()}),
                );
            };
            if approval != review {
                return Err(Refusal::Stale);
            }
            let ms = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map_err(|_| Refusal::Offline)?
                .as_millis();
            let saved_unix_ms = Revision(u64::try_from(ms).map_err(|_| Refusal::Offline)?);
            let id = archive.write(
                index,
                Some(Saved {
                    saved_unix_ms,
                    text,
                }),
            )?;
            Ok(json!({"id":id,"savedUnixMs":saved_unix_ms}))
        }
        [verb] if verb == "list" => {
            let archive = Archive::load()?;
            let mut entries = Vec::new();
            for slot in archive.slots.iter().flatten() {
                if let Some(saved) = &slot.saved {
                    entries.push(json!({"id":slot.revision,"savedUnixMs":saved.saved_unix_ms,"cut":saved.text.cut}));
                }
            }
            let unavailable = archive.slots.iter().filter(|s| s.is_none()).count();
            Ok(json!({"entries":entries,"unavailable":unavailable,"limit":SLOTS.len()}))
        }
        [verb, id] if matches!(verb.as_str(), "read" | "discard-review" | "discard") => {
            let id: OperationId = id.parse().map_err(|_| Refusal::Invalid)?;
            let approval = (verb == "discard").then(approval).transpose()?;
            let mut archive = Archive::load()?;
            let (index, saved) = archive.find(id)?;
            if verb == "read" {
                return Ok(json!({"id":id,"savedUnixMs":saved.saved_unix_ms,"text":saved.text}));
            }
            let review = archive.review("discard", &(id, saved))?;
            let Some(approval) = approval else {
                return Ok(
                    json!({"id":id,"review":review,"savedUnixMs":saved.saved_unix_ms,"cut":saved.text.cut}),
                );
            };
            if approval != review {
                return Err(Refusal::Stale);
            }
            archive.write(index, None)?;
            Ok(json!({"discarded":id}))
        }
        _ => Err(Refusal::Invalid),
    }
}

pub(super) fn run(args: &[String]) -> io::Result<()> {
    match execute(args) {
        Ok(result) => print_private(&result),
        Err(reason) => print_outcome(Outcome::Refused(reason)),
    }
}
