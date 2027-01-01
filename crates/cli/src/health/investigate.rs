//! Interpret one redacted report. No client connection, file discovery, log
//! collection or automatic action. Only the chosen category belongs in a draft.
use super::*;
use serde_json::json;

#[derive(Serialize)]
struct Finding {
    title: &'static str,
    evidence: String,
    check: &'static str,
    issue: String,
}

pub(super) fn run(args: &[String], limit: u64) -> io::Result<()> {
    let input = match args {
        [] => {
            let mut body = Vec::new();
            io::stdin().take(limit + 1).read_to_end(&mut body)?;
            if body.len() as u64 > limit {
                return print_outcome(Outcome::Refused(Refusal::Exhausted));
            }
            body
        }
        [flag, path] if flag == "--file" => match private_copy::read(path, limit) {
            Ok((body, _)) => body,
            Err(reason) => return print_outcome(Outcome::Refused(reason)),
        },
        _ => return Err(invalid()),
    };
    match export::report(&input).and_then(investigate) {
        Ok(findings) => print_private(&json!({"findings": findings})),
        Err(reason) => print_outcome(Outcome::Refused(reason)),
    }
}

fn investigate(d: Diagnostics<'_>) -> Result<Vec<Finding>, Refusal> {
    // Avoid interpreting mutually exclusive states as actionable evidence.
    // The live, journal and checkpoint observations need not be simultaneous.
    let has_checkpoint = !matches!(d.checkpoint, Comparison::Unavailable | Comparison::Absent);
    if has_checkpoint != d.saved.is_some()
        || has_checkpoint != d.fallback.is_some()
        || d.storage_stage.is_some() && d.storage_fault.is_none()
        || d.storage_fault.is_some()
            && (!matches!(d.checkpoint, Comparison::Unavailable)
                || d.journal.is_some()
                || d.pending.is_some())
        || d.interrupted_owner_losses.is_some() && !matches!(d.checkpoint, Comparison::Interrupted)
        || d.exited > d.programs
        || d.drained > d.programs
        || d.owner_losses
            .as_ref()
            .is_some_and(|l| l.total > d.programs)
        || [&d.owner_losses, &d.interrupted_owner_losses]
            .into_iter()
            .flatten()
            .any(|l| l.without_exit > l.total || l.without_drain > l.total)
        || d.journal.as_ref().is_some_and(|j| {
            j.ordinary_remaining
                .max(j.end_remaining)
                .max(j.recover_remaining)
                > j.capacity
        })
    {
        return Err(Refusal::Invalid);
    }
    let mut findings = Vec::new();
    let mut add = |title, evidence: String, check, category: &str| {
        // Construct the draft separately. Even valid aggregate counts,
        // unrelated findings and local advice stay out of the clipboard.
        let issue = format!(
            "Gentrix · {title}\n\nClient {} · Protocol {}\nData health reported: {category}.\n\nSource: one redacted report. Cause and current state not verified.",
            d.client_version, d.protocol
        );
        findings.push(Finding {
            title,
            evidence,
            check,
            issue,
        });
    };
    if [d.node_version, d.keeper_version]
        .into_iter()
        .flatten()
        .any(|v| v != d.client_version)
    {
        add(
            "Different component versions",
            format!(
                "Client {} · Node {} · Keeper {}. Version differences alone do not establish a failure.",
                d.client_version,
                d.node_version.unwrap_or("unknown"),
                d.keeper_version.unwrap_or("unknown")
            ),
            "Check negotiated capabilities on the original desk. Do not restart a keeper with running jobs to make versions match.",
            "different reported component versions",
        );
    }
    if let Some(fault) = d.storage_fault {
        let stage = d.storage_stage.map_or_else(
            || "unknown".into(),
            |s| json!(s).as_str().unwrap().to_owned(),
        );
        let category = format!(
            "storage blocked ({}, stage: {stage})",
            json!(fault).as_str().unwrap()
        );
        let check = match (d.storage_stage, fault) {
            (Some(StorageStage::Runtime), _) => {
                "Verify the installed storage runtime. Preserve the original catalog and checkpoints. Repair the installation, not the saved files."
            }
            (Some(StorageStage::RequestDeadline | StorageStage::WorkerStopped), _) => {
                "A missing reply does not establish failure. Check the storage service and the original operation receipt after repair. Do not submit again on a timeout."
            }
            (Some(StorageStage::StartupDeadline), _) => {
                "Check the original mount and storage latency. A missed startup deadline does not establish corruption."
            }
            (Some(StorageStage::Observation), _) => {
                "Compare live program state with recovery evidence. A missing exit record does not prove the program is running."
            }
            (_, StorageFault::Full) => {
                "Check available bytes and inodes under Disk use. Check quotas separately. Preserve the catalog, checkpoints and operation receipts."
            }
            (_, StorageFault::Locked) => {
                "Check which node holds the original catalog. Do not remove lock files or start a second writer."
            }
            (_, StorageFault::Damaged) => {
                "Preserve the complete private store. Check the original mount and known backups before repair. Do not initialize an empty replacement."
            }
            (_, StorageFault::Access) => {
                "Check ownership, permissions and read-only mounts on the original private directories. Do not grant public access."
            }
            (_, StorageFault::Unavailable) => {
                "Check the original mount, storage service and free space. An unavailable catalog is not an empty desk."
            }
        };
        add(
            "Private storage blocked",
            format!(
                "{category}. Saved layout, journal capacity and pending operations are unknown. Keep the keeper running."
            ),
            check,
            &category,
        );
    }
    for (losses, title, category) in [
        (
            d.owner_losses,
            "Terminal owner loss",
            "terminal owner loss in the keeper observation",
        ),
        (
            d.interrupted_owner_losses,
            "Earlier terminal owner loss",
            "terminal owner loss in the interrupted checkpoint",
        ),
    ] {
        if let Some(losses) = losses
            && losses.total > 0
        {
            add(
                title,
                format!(
                    "Recorded: {}. Exit unknown: {}. Output drain unknown: {}. The last two counts can overlap.",
                    losses.total, losses.without_exit, losses.without_drain
                ),
                "Check the exact task, leader exit and output drain in Activity or Recovery. Verify conversation and external work separately. Owner loss alone does not establish a cause or exit.",
                category,
            );
        }
    }
    if let Some(pending) = d.pending
        && pending > 0
    {
        add(
            "Outstanding operation receipts",
            format!(
                "Pending reservations: {pending}. Dispatch and completion are not established."
            ),
            "Inspect the original operation IDs in Operations before repeating work. A reservation is not a failed launch.",
            "reservations without published receipts",
        );
    }
    if let Some(journal) = d.journal
        && journal.ordinary_remaining == 0
    {
        add(
            "Ordinary journal capacity exhausted",
            format!(
                "End slots: {}. Recover slots: {}. These limits overlap.",
                journal.end_remaining, journal.recover_remaining
            ),
            "Check the operation journal before launching or changing layout. Existing jobs and receipt lookups do not require another ordinary slot. Do not delete the catalog.",
            "no ordinary operation slots remaining",
        );
    }
    if d.fallback == Some(true) {
        add(
            "Earlier complete checkpoint selected",
            "A newer generation was incomplete.".into(),
            "Compare the save time, recorded exits and later operations. Preserve all generations before repair.",
            "checkpoint fallback",
        );
    }
    match d.checkpoint {
        Comparison::Interrupted => add(
            "Interrupted layout",
            "The saved layout came from another keeper. This is not a live attachment.".into(),
            "Inspect the saved task and its recovery evidence. Verify external results before any new launch.",
            "checkpoint from an earlier keeper",
        ),
        Comparison::Behind | Comparison::Different => {
            let category = if matches!(d.checkpoint, Comparison::Behind) {
                "keeper ahead of the checkpoint"
            } else {
                "different keeper and checkpoint layouts"
            };
            add(
                "Layout comparison needs a refresh",
                format!("Observed: {category}. These were separate reads."),
                "Refresh Data health. If the difference persists, preserve the original checkpoint and inspect recent operations before changing layout.",
                category,
            );
        }
        Comparison::Unavailable if d.storage_fault.is_none() => add(
            "Checkpoint unavailable",
            "The report could not establish saved state.".into(),
            "Check service compatibility and refresh Data health. Unknown does not mean absent.",
            "checkpoint status unknown",
        ),
        _ => (),
    }
    if d.storage_fault.is_none() && (d.journal.is_none() || d.pending.is_none()) {
        let category = match (d.journal.is_none(), d.pending.is_none()) {
            (true, true) => "journal capacity and pending count unknown",
            (true, false) => "journal capacity unknown",
            _ => "pending count unknown",
        };
        add(
            "Incomplete operation evidence",
            format!("Observed: {category}. No zero count inferred."),
            "Check service capabilities and refresh Operations. Verify any uncertain request against its original receipt.",
            category,
        );
    }
    Ok(findings)
}
