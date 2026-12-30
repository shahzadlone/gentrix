//! Read-only observations on one connection. The diagnostic is constructed
//! from counts and enums, never by scrubbing a serialized desk or error log.
use super::*;
use serde::{Deserialize, Serialize};

pub(super) mod export;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Counts {
    spaces: usize,
    tabs: usize,
    parked: usize,
    ended: usize,
    removed: usize,
}

impl From<&Layout> for Counts {
    fn from(layout: &Layout) -> Self {
        Self {
            spaces: 1 + layout.spaces.len(),
            tabs: layout.tabs.len(),
            parked: layout
                .tabs
                .iter()
                .filter(|t| t.hold.is_some() && t.end.is_none())
                .count(),
            ended: layout.tabs.iter().filter(|t| t.end.is_some()).count(),
            removed: layout.closed.len(),
        }
    }
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Comparison {
    Unavailable,
    Absent,
    Interrupted,
    Matches,
    Behind,
    Different,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Diagnostics<'a> {
    schema: u8,
    client_version: &'a str,
    protocol: u16,
    live: Counts,
    programs: usize,
    exited: usize,
    drained: usize,
    temporary: Option<usize>,
    emergency_stop: bool,
    storage_fault: Option<StorageFault>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    storage_stage: Option<StorageStage>,
    checkpoint: Comparison,
    saved: Option<Counts>,
    fallback: Option<bool>,
    journal: Option<Journal>,
    pending: Option<usize>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Local {
    instance: Instance,
    revision: Revision,
    saved_revision: Option<Revision>,
    serial: Option<Revision>,
    saved_unix_ms: Option<Revision>,
    diagnostics: Diagnostics<'static>,
}

pub(super) fn show(client: &mut Client, args: &[String]) -> io::Result<()> {
    let redacted = match args {
        [] => false,
        [flag] if flag == "--redacted" => true,
        _ => return Err(invalid()),
    };
    // Read saved state first. A later keeper observation can legitimately be
    // ahead of it. Neither the comparison nor capacity is a write admission.
    let mut known = false;
    let mut saved = None;
    let mut journal = None;
    let mut pending = None;
    if tabs::storage(client)?.is_none() {
        for (name, action) in [
            ("layout.saved", Action::Saved {}),
            ("journal.status", Action::Journal {}),
            ("operation.pending", Action::Pending {}),
        ] {
            if !client.supports(name) {
                continue;
            }
            match client.request(action)? {
                Outcome::Saved(record) => {
                    known = true;
                    saved = record;
                }
                Outcome::Journal(budget) => journal = Some(budget),
                Outcome::Pending(operations) => pending = Some(operations.len()),
                Outcome::Refused(Refusal::StorageBlocked | Refusal::Busy | Refusal::Unknown) => {
                    break;
                }
                _ => return Err(invalid()),
            }
        }
    }
    let temporary = if client.supports("storage.temporary") {
        Some(client.temporaries()?.len())
    } else {
        None
    };
    let observation = events::observe(client, None)?;
    let live = &observation.layout;
    let (storage_fault, storage_stage) = tabs::storage_status(client)?;
    if storage_fault.is_some() {
        // A fault can latch between reads. Do not show prior admission
        // counts or an apparently intact head as currently verified.
        known = false;
        saved = None;
        journal = None;
        pending = None;
    }
    let checkpoint = match &saved {
        None if !known => Comparison::Unavailable,
        None => Comparison::Absent,
        Some(s) if s.layout.instance != live.instance => Comparison::Interrupted,
        Some(s) if s.layout == *live => Comparison::Matches,
        Some(s) if s.layout.revision < live.revision => Comparison::Behind,
        Some(_) => Comparison::Different,
    };
    let programs = &observation.programs;
    let diagnostics = Diagnostics {
        schema: 1,
        client_version: env!("CARGO_PKG_VERSION"),
        protocol: VERSION,
        live: Counts::from(live),
        programs: programs.len(),
        exited: programs.iter().filter(|p| p.exit.is_some()).count(),
        drained: programs.iter().filter(|p| p.eof).count(),
        temporary,
        emergency_stop: client.supports("run.emergency"),
        storage_fault,
        storage_stage,
        checkpoint,
        saved: saved.as_ref().map(|s| Counts::from(&s.layout)),
        fallback: saved.as_ref().map(|s| s.fallback),
        journal,
        pending,
    };
    if redacted {
        println!("{}", serde_json::to_string_pretty(&diagnostics)?);
    } else {
        let local = Local {
            instance: live.instance,
            revision: live.revision,
            saved_revision: saved.as_ref().map(|s| s.layout.revision),
            serial: saved.as_ref().map(|s| s.serial),
            saved_unix_ms: saved.as_ref().map(|s| s.saved_unix_ms),
            diagnostics,
        };
        println!("{}", serde_json::to_string(&local)?);
    }
    Ok(())
}
