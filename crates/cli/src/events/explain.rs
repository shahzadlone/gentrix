use super::*;

#[derive(serde::Serialize)]
pub(super) struct Explanation {
    sequence: Revision,
    title: &'static str,
    scope: String,
    limit: &'static str,
    undo: &'static str,
    inspect: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    receipt: Option<describe::observe::Request<'static>>,
}

fn process(program: Program) -> String {
    let t = program.target;
    let exit = match program.exit {
        Some(n) if n < 0 => format!("Signal {}", n.unsigned_abs()),
        Some(n) => format!("Exited ({n})"),
        None => "No exit observed".into(),
    };
    let output = if program.eof {
        "drained"
    } else if program.owner_loss.is_some() {
        "unknown"
    } else {
        "open"
    };
    let mut text = format!(
        "Pane {} · Occupant {}\nRun {} · Attempt {}\n{} × {} · {exit} · Output {output}",
        t.pane, t.occupant.0, t.run, t.attempt, program.size.cols, program.size.rows
    );
    for (name, fact) in [
        ("Workload", program.workload_oom),
        (
            "Terminal owner",
            program.owner_loss.and_then(|loss| loss.owner_oom),
        ),
    ] {
        if let Some(fact) = fact {
            use std::fmt::Write;
            write!(text, "\n{name} scope").unwrap();
            if let Some(kills) = fact.kills {
                write!(text, " · Kernel OOM kills: {}", kills.0).unwrap();
            }
            if let Some(report) = fact.oomd {
                let reason = match report.reason {
                    OomdReason::MemoryPressure => "memory pressure",
                    OomdReason::MemoryUsed => "memory and swap use",
                };
                write!(
                    text,
                    " · Targeted by systemd-oomd ({reason}) · Report received {} ms since boot",
                    report.received_ms.0
                )
                .unwrap();
            }
            write!(
                text,
                " · Invocation {} · {}–{} ms since boot · Victim PID unverified",
                fact.invocation, fact.since_ms.0, fact.observed_ms.0
            )
            .unwrap();
        }
    }
    text
}

fn signal(stop: Stop) -> String {
    let result = match stop.state {
        StopState::Requested => "SIGTERM requested",
        StopState::Blocked => "Blocked",
        StopState::Unknown => "Result unknown",
        StopState::Exited => "Already exited",
    };
    format!("Pane {} · {result}", stop.pane)
}

pub(super) fn describe(instance: Instance, event: &Event, receipts: bool) -> Explanation {
    const SIGNAL: &str =
        "A signal request does not prove exit or output drain. Check the original job separately.";
    const NO_RETRY: &str =
        "A delivered signal cannot be recalled. Do not repeat an uncertain request.";
    let (title, scope, limit, undo, operation) = match event.activity {
        Activity::SpaceCreated { operation, space } => (
            "Space created",
            format!("Space {space}"),
            "Creating a space does not prove a shell was launched.",
            "No automatic undo. A shell launch has its own operation.",
            Some(operation),
        ),
        Activity::SpaceRenamed {
            operation,
            space,
            revision,
        } => (
            "Space renamed",
            format!("Space {space} · Layout revision {}", revision.0),
            "Only the name changed. Tabs, jobs and input grants stayed in place.",
            "To change it back, rename the space again using the current layout revision.",
            Some(operation),
        ),
        Activity::Opened {
            operation,
            task,
            revision,
            space,
            split,
            program,
        } => {
            let placement = match split {
                Some((anchor, side)) => format!("{side:?} of {anchor}"),
                None => "New tab".to_owned(),
            };
            let space = space.map_or_else(|| "Home".to_owned(), |id| id.to_string());
            (
                "Program opened",
                format!(
                    "Space {space} · Revision {} · {placement}\ntask:{task}\n{}",
                    revision.0,
                    process(program)
                ),
                "Launch is not evidence of successful completion or a current writer.",
                "Closing a window only detaches. Stopping the job requires a separate review.",
                Some(operation),
            )
        }
        Activity::Program(program) if program.owner_loss.is_some() => (
            "Terminal owner unavailable",
            process(program),
            "Last observations only. Loss of the terminal owner does not identify a cause or prove program exit.",
            "Nothing restarted. Check the original task and any external effects before acting.",
            None,
        ),
        Activity::Program(program) => (
            "Program observation",
            process(program),
            "Size, leader exit and output drain are observations, not a layout change or proof that a pane closed.",
            "No action to undo. Exit cannot be reversed.",
            None,
        ),
        Activity::Promoted {
            operation,
            revision,
        } => (
            "Scratch tab bound to project",
            format!("Tab revision {}", revision.0),
            "Existing tasks kept their addresses and programs. Future splits use the saved project root.",
            "No automatic reversal. Saving a root and binding a tab are separate decisions. Files did not move.",
            Some(operation),
        ),
        Activity::Rearranged {
            operation,
            revision,
        } => (
            "Layout rearranged",
            format!("Tab revision {}", revision.0),
            "Placement changed; no job or grant was transferred. This event does not contain the previous tree.",
            "Review shared undo or redo on this tab if available. A later edit may have replaced that history.",
            Some(operation),
        ),
        Activity::Moved {
            operation,
            revision,
            source,
            destination,
        } => (
            "Tab moved",
            format!(
                "Tab revision {}\nFrom space {source}\nTo space {destination}",
                revision.0
            ),
            "One tab of a possibly grouped move. Its programs did not move to another machine.",
            "Moving back requires a new review against current revisions.",
            Some(operation),
        ),
        Activity::Transferred {
            operation,
            pane,
            source,
            destination,
            retired,
        } => (
            "Pane transferred",
            format!(
                "Pane {pane}\nFrom tab {} · Revision {}{}\nTo tab {} · Revision {}",
                source.tab,
                source.revision.0,
                if retired { " · Retired" } else { "" },
                destination.tab,
                destination.revision.0
            ),
            "Source and destination each report the same operation. The original job continues under the same identity.",
            "Reposition with a new review. A retired tab ID cannot be reused.",
            Some(operation),
        ),
        Activity::ReviewDue {
            operation,
            revision,
            deadline_ms,
            observed_ms,
        } => (
            "Park review due",
            format!(
                "Tab revision {}\nHold {operation}\nDeadline {} ms since boot · Observed {} ms since boot",
                revision.0, deadline_ms.0, observed_ms.0
            ),
            "Review reminder only. No signal, input grant or layout change. The receipt is for the original Park.",
            "Check Parked for the current hold before deciding. This event cannot end or recover work.",
            Some(operation),
        ),
        Activity::Changed {
            operation,
            revision,
            hold,
            ended,
        } => {
            let (title, limit, undo) = if ended {
                (
                    "Tab ended",
                    "End is not proof that every leader exited. Inspect the individual results.",
                    "End is irreversible. No automatic restart or recovery.",
                )
            } else if hold.is_some_and(|h| h.operation != operation) {
                (
                    "End incomplete",
                    "The original hold remains. Some jobs may have received a signal. Check each result separately.",
                    "No timer restart. Recovery cannot undo a signal. Do not repeat an uncertain request.",
                )
            } else if hold.is_some() {
                (
                    "Tab parked",
                    "The tab is held, not stopped. A timer is a review threshold, not a signal.",
                    "Recover this exact tab using its current revision and original hold.",
                )
            } else {
                (
                    "Tab recovered",
                    "Recovery releases a hold. It does not restart a stopped program or grant input.",
                    "Parking again requires a new review and creates a new hold.",
                )
            };
            let mut scope = format!("Tab revision {}", revision.0);
            if let Some(hold) = hold {
                let duration = hold
                    .seconds
                    .map_or_else(|| "Unlimited".to_owned(), |s| format!("Review after {s} s"));
                scope.push_str(&format!("\nHold {} · {duration}", hold.operation));
            }
            (title, scope, limit, undo, Some(operation))
        }
        Activity::Closed {
            operation,
            revision,
            pane,
        } => (
            "Pane removed",
            format!("Pane {pane} · Tab revision {}", revision.0),
            "Removed a finished split after both exit and output drain. No signal was sent.",
            "No undo. Retained output is read-only for the life of this keeper.",
            Some(operation),
        ),
        Activity::Signal {
            operation,
            revision,
            stop,
        } => (
            "Stop job",
            format!("{} · Tab revision {}", signal(stop), revision.0),
            SIGNAL,
            NO_RETRY,
            Some(operation),
        ),
        Activity::Emergency { stop, .. } => (
            "Emergency stop",
            signal(stop),
            "No durable record. Only the latest emergency result for this job is retained. A signal request is not proof of exit.",
            NO_RETRY,
            None,
        ),
    };
    let inspect = match event.activity {
        Activity::Emergency { review, stop } => Some(format!(
            "gentrix emergency-inspect {} {} {review}",
            instance.keeper, stop.pane
        )),
        _ => operation.map(|op| {
            format!(
                "gentrix inspect {op} --instance {} {}",
                instance.boot, instance.keeper
            )
        }),
    };
    Explanation {
        sequence: event.sequence,
        title,
        scope,
        limit,
        undo,
        inspect,
        receipt: operation
            .filter(|_| receipts)
            .map(|op| describe::observe::receipt(instance, op)),
    }
}
