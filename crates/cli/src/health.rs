//! Read-only observations on one connection. The diagnostic is constructed
//! from counts and enums, never by scrubbing a serialized desk or error log.
use super::*;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

pub(super) mod export;
mod impact;
mod investigate;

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

// These counts overlap. An owner can disappear after both an observed
// leader exit and EOF. Neither observation can be inferred from the loss.
#[derive(Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct OwnerLosses {
    total: usize,
    without_exit: usize,
    without_drain: usize,
}

impl OwnerLosses {
    fn record(&mut self, exited: bool, drained: bool) {
        self.total += 1;
        self.without_exit += usize::from(!exited);
        self.without_drain += usize::from(!drained);
    }

    fn interrupted(saved: &SavedLayout) -> Self {
        let mut counts = Self::default();
        if !saved.observed_losses.is_empty() {
            let exits: HashMap<_, _> = saved
                .observed_exits
                .iter()
                .map(|exit| (exit.target.run, &exit.target))
                .collect();
            for loss in &saved.observed_losses {
                let exited = exits.get(&loss.target.run).copied() == Some(&loss.target);
                counts.record(exited, loss.drained);
            }
        }
        counts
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
    #[serde(default, skip_serializing_if = "Option::is_none")]
    node_version: Option<&'a str>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    keeper_version: Option<&'a str>,
    protocol: u16,
    live: Counts,
    programs: usize,
    exited: usize,
    drained: usize,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    owner_losses: Option<OwnerLosses>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    interrupted_owner_losses: Option<OwnerLosses>,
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
struct Gap {
    capability: &'static str,
    effect: &'static str,
}

#[derive(Serialize)]
struct Negotiation {
    negotiated: usize,
    missing: Vec<Gap>,
}

impl Negotiation {
    fn read(client: &Client) -> Self {
        // Client::connect offers the entire registry. A permission refusal
        // or storage block does not remove the negotiated wire method.
        let mut missing: Vec<_> = gentrix_local::METHOD_EFFECTS
            .iter()
            .filter(|&&(name, _)| !client.supports(name))
            .map(|&(capability, effect)| Gap { capability, effect })
            .collect();
        missing.sort_unstable_by_key(|gap| gap.capability);
        Self {
            negotiated: gentrix_local::METHODS.len() - missing.len(),
            missing,
        }
    }
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Components {
    instance: Instance,
    client_version: &'static str,
    protocol: u16,
    transport: &'static str,
    node: Option<RunningService>,
    keeper: Option<RunningService>,
    #[serde(skip_serializing_if = "Option::is_none")]
    negotiation: Option<Negotiation>,
}

// No arbitrary build metadata in forwarded or exported versions.
fn release(version: &str) -> bool {
    let mut numbers = version.split('.');
    (0..3).all(|_| {
        numbers.next().is_some_and(|part| {
            !part.starts_with('+')
                && (part == "0" || !part.starts_with('0'))
                && part.parse::<u16>().is_ok()
        })
    }) && numbers.next().is_none()
}

fn components(client: &mut Client, redacted: bool) -> io::Result<Components> {
    let (node, keeper) = if client.supports("host.components") {
        match client.request(Action::Components {})? {
            Outcome::Components {
                node: Some(node),
                keeper,
            } => (Some(node), keeper),
            _ => return Err(invalid()),
        }
    } else {
        (None, None)
    };
    if [&node, &keeper]
        .into_iter()
        .flatten()
        .any(|s| s.protocol != VERSION || !release(&s.version))
    {
        return Err(invalid());
    }
    // The local handshake accepts exactly VERSION on each connected hop.
    Ok(Components {
        instance: client.instance(),
        client_version: env!("CARGO_PKG_VERSION"),
        protocol: VERSION,
        transport: "local_unix",
        node,
        keeper,
        negotiation: (!redacted).then(|| Negotiation::read(client)),
    })
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Local<'a> {
    instance: Instance,
    transport: &'static str,
    node_uptime_seconds: Option<Revision>,
    keeper_uptime_seconds: Option<Revision>,
    negotiation: Option<Negotiation>,
    revision: Revision,
    saved_revision: Option<Revision>,
    serial: Option<Revision>,
    saved_unix_ms: Option<Revision>,
    diagnostics: Diagnostics<'a>,
}

pub(super) fn show(client: &mut Client, args: &[String]) -> io::Result<()> {
    let redacted = match args {
        [] => false,
        [flag] if flag == "--redacted" => true,
        [flag] if flag == "--impact" => return impact::show(client),
        [flag] if flag == "--limits" => {
            return match client.request(Action::KeeperCapacity {})? {
                Outcome::KeeperCapacity(sample) if sample.instance == client.instance() => {
                    print_private(&sample)
                }
                Outcome::Refused(reason) => print_outcome(Outcome::Refused(reason)),
                _ => Err(invalid()),
            };
        }
        [flag] if flag == "--components" => return print_private(&components(client, false)?),
        _ => return Err(invalid()),
    };
    let services = components(client, redacted)?;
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
    let mut exited = 0;
    let mut drained = 0;
    let mut losses = OwnerLosses::default();
    for program in programs {
        exited += usize::from(program.exit.is_some());
        drained += usize::from(program.eof);
        if program.owner_loss.is_some() {
            losses.record(program.exit.is_some(), program.eof);
        }
    }
    let interrupted_owner_losses = saved
        .as_deref()
        .filter(|s| s.layout.instance != live.instance)
        .filter(|_| client.supports("layout.losses") && client.supports("layout.exits"))
        .map(OwnerLosses::interrupted);
    let diagnostics = Diagnostics {
        schema: 1,
        client_version: services.client_version,
        node_version: services.node.as_ref().map(|s| s.version.as_str()),
        keeper_version: services.keeper.as_ref().map(|s| s.version.as_str()),
        protocol: services.protocol,
        live: Counts::from(live),
        programs: programs.len(),
        exited,
        drained,
        owner_losses: client.supports("run.interruptions").then_some(losses),
        interrupted_owner_losses,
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
            transport: services.transport,
            node_uptime_seconds: services.node.as_ref().map(|s| s.uptime_seconds),
            keeper_uptime_seconds: services.keeper.as_ref().map(|s| s.uptime_seconds),
            negotiation: services.negotiation,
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
