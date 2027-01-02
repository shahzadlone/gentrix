//! Explicit, device-only terminal text. No hook in launch, attach or shutdown.
mod capture;
mod copy;

use super::*;
use capture::Text;
use protection::{Envelope, Protection, Purpose};
use serde::{Deserialize, Serialize};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::time::{SystemTime, UNIX_EPOCH};

pub(super) const SLOTS: [&str; 8] = [
    "text-1", "text-2", "text-3", "text-4", "text-5", "text-6", "text-7", "text-8",
];

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Saved {
    saved_unix_ms: Revision,
    text: Text,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    restored: Option<Restore>,
}

// Keep the direct source for lost-reply inspection and the original ID
// across export/restore cycles. Each publication has its own slot revision.
#[derive(Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Restore {
    source: OperationId,
    original: OperationId,
    restored_unix_ms: Revision,
}

impl Saved {
    fn entry(&self, id: OperationId) -> serde_json::Value {
        let mut entry = json!({"id":id,"savedUnixMs":self.saved_unix_ms,"cut":self.text.cut});
        if let Some(restored) = self.restored {
            entry["restored"] = json!(restored);
        }
        entry
    }

    fn original(&self, id: OperationId) -> OperationId {
        self.restored.map_or(id, |r| r.original)
    }
}

fn now_ms() -> Result<Revision, Refusal> {
    let ms = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| Refusal::Offline)?
        .as_millis();
    Ok(Revision(u64::try_from(ms).map_err(|_| Refusal::Offline)?))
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
) -> Result<(Envelope, Slot), &'static str> {
    record.select(name);
    let sealed = record
        .read::<Envelope>()
        .map_err(|_| "unreadable")?
        .ok_or("missing")?;
    let slot = protection.open(name, &sealed).map_err(|_| "unverified")?;
    Ok((sealed, slot))
}

// No output, identifiers or approvals. Only classify a slot after the
// collection header has been verified with the original device key.
fn status() -> serde_json::Value {
    let sample = private::Record::inspect_output(|record| {
        let header = match record.read::<Envelope>() {
            Ok(Some(header)) => header,
            Ok(None) => {
                return json!({"state":match record.is_empty() {
                    Ok(true) => "empty", Ok(false) => "missing_header", Err(_) => "unavailable",
                }});
            }
            Err(_) => return json!({"state":"unreadable_header"}),
        };
        let protection = match Protection::unlock(&header) {
            Ok(protection) => protection,
            Err(Refusal::Offline | Refusal::Unsupported) => {
                return json!({"state":"keyring_unavailable"});
            }
            Err(Refusal::Denied) => return json!({"state":"key_unavailable"}),
            Err(_) => return json!({"state":"unverified_header"}),
        };
        let mut slots = serde_json::Map::new();
        let mut complete = true;
        for name in SLOTS {
            let state = match read_slot(record, &protection, name) {
                Ok((_, slot)) if slot.saved.is_some() => "saved",
                Ok(_) => "empty",
                Err(reason) => {
                    complete = false;
                    reason
                }
            };
            slots.insert(name.into(), state.into());
        }
        json!({"state":if complete {"checked"} else {"partial"}, "slots":slots})
    });
    match sample {
        Ok(Some(report)) => report,
        Ok(None) => json!({"state":"absent"}),
        Err(e) if e.kind() == io::ErrorKind::WouldBlock => json!({"state":"busy"}),
        Err(_) => json!({"state":"unavailable"}),
    }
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
            .map(|name| {
                read_slot(&mut record, &protection, name)
                    .ok()
                    .map(|(_, slot)| slot)
            })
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
            let protection = Protection::create(Purpose::Output)?;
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

fn scope(task: &str, exact: &str) -> Result<(TaskId, Target), Refusal> {
    let Selector::Task(task) = selector(task, false).map_err(|_| Refusal::Invalid)? else {
        return Err(Refusal::Invalid);
    };
    Ok((
        task,
        serde_json::from_str(exact).map_err(|_| Refusal::Invalid)?,
    ))
}

fn execute(args: &[String]) -> Result<serde_json::Value, Refusal> {
    match args {
        [verb] if verb == "status" => Ok(status()),
        [group, verb, id, folder]
            if group == "export" && matches!(verb.as_str(), "review" | "save") =>
        {
            let id = id.parse().map_err(|_| Refusal::Invalid)?;
            copy::export(id, folder, (verb == "save").then(approval).transpose()?)
        }
        [group, verb, file] if group == "restore" && matches!(verb.as_str(), "review" | "save") => {
            copy::restore(file, verb == "save", approval()?)
        }
        [verb, file] if matches!(verb.as_str(), "check-copy" | "read-copy") => {
            copy::inspect(file, (verb == "read-copy").then(approval).transpose()?)
        }
        [verb, task, flag, exact, options @ ..]
            if matches!(verb.as_str(), "review" | "save") && flag == "--target" =>
        {
            let (options, explain) = match options {
                [rest @ .., flag] if flag == "--explain" && verb == "review" => (rest, true),
                _ => (options, false),
            };
            let (rest, cells) = output::cell_option(options);
            if !rest.is_empty() {
                return Err(Refusal::Invalid);
            }
            let (task, target) = scope(task, exact)?;
            let approval = (verb == "save").then(approval).transpose()?;
            let mut archive = Archive::load()?;
            let index = match archive.free() {
                Err(Refusal::Exhausted) if explain => return Ok(json!({"limit":"collection"})),
                other => other?,
            };
            let text = match capture::capture(task, target, cells) {
                Err(Refusal::Exhausted) if explain => return Ok(json!({"limit":"capture"})),
                other => other?,
            };
            if !text.fits() {
                if !explain {
                    return Err(Refusal::Exhausted);
                }
                let limit = if cells && text.fits_without_cells() {
                    "cells"
                } else {
                    "capture"
                };
                return Ok(json!({"limit":limit}));
            }
            let review = archive.review("save", &text)?;
            let Some(approval) = approval else {
                return Ok(
                    json!({"review": review, "text": text, "first":archive.protection.is_none()}),
                );
            };
            if approval != review {
                return Err(Refusal::Stale);
            }
            let saved_unix_ms = now_ms()?;
            let id = archive.write(
                index,
                Some(Saved {
                    saved_unix_ms,
                    text,
                    restored: None,
                }),
            )?;
            Ok(json!({"id":id,"savedUnixMs":saved_unix_ms}))
        }
        [verb, args @ ..] if matches!(verb.as_str(), "list" | "search") => {
            let selection = match args {
                [] => None,
                [task, flag, exact] if flag == "--target" => Some(scope(task, exact)?),
                _ => return Err(Refusal::Invalid),
            };
            // Never wait on stdin with the private collection locked.
            let query = (verb == "search")
                .then(output::read_literal)
                .transpose()
                .map_err(|_| Refusal::Invalid)?;
            let archive = Archive::load()?;
            let mut entries = Vec::new();
            let (mut scanned, mut partial) = (0, 0);
            for slot in archive.slots.iter().flatten() {
                let Some(saved) = &slot.saved else { continue };
                let cut = &saved.text.cut;
                if selection.is_some_and(|pair| pair != (cut.task, cut.target)) {
                    continue;
                }
                if let Some(query) = &query {
                    scanned += 1;
                    partial += usize::from(cut.history_gap || cut.omitted_rows != 0);
                    let Some((start, end)) =
                        search::first_literal(&saved.text.history, saved.text.screen_rows(), query)
                    else {
                        continue;
                    };
                    let mut entry = saved.entry(slot.revision);
                    entry["start"] = json!(start);
                    entry["end"] = json!(end);
                    entries.push(entry);
                } else {
                    entries.push(saved.entry(slot.revision));
                }
            }
            // An unreadable slot cannot be attributed to any particular run.
            let unavailable = archive.slots.iter().filter(|s| s.is_none()).count();
            let mut reply =
                json!({"entries":entries,"unavailable":unavailable,"limit":SLOTS.len()});
            if query.is_some() {
                reply["scanned"] = json!(scanned);
                reply["partialHistory"] = json!(partial);
            }
            if let Some((task, target)) = selection {
                reply["scope"] = json!({"task":task,"target":target});
            }
            Ok(reply)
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
