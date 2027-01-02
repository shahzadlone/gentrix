//! A device-local claim, not an instruction to write the terminal, contact
//! the claimed provider, run a command or create a native session link.
use super::*;

pub(super) fn explain(client: &mut Client, target: Target, screen: bool) -> io::Result<()> {
    if !client.supports(if screen {
        "program.screen_hint"
    } else {
        "program.evidence"
    }) {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    match client.request(Action::ProgramEvidence { target, screen })? {
        Outcome::ProgramEvidence(cut)
            if cut.target == target
                && cut.working_helpers.saturating_add(cut.blocked_helpers) <= REPORT_LIMIT
                && (cut.screen.status != ScreenCheck::NotRequested) == screen
                && (cut.source == EvidenceSource::Screen)
                    == (cut.screen.status == ScreenCheck::Matched) =>
        {
            print_private(&cut)
        }
        Outcome::Refused(reason) => print_outcome(Outcome::Refused(reason)),
        _ => Err(invalid()),
    }
}

pub(super) fn inspect(client: &mut Client, target: Target) -> io::Result<()> {
    if !client.supports("program.reporter") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    match client.request(Action::Reporter { target })? {
        Outcome::Reporter(history)
            if history.target == target
                && history.events.len() <= REPORTER_LIMIT
                && history
                    .events
                    .first()
                    .is_none_or(|e| e.sequence == history.sequence)
                && history.events.windows(2).all(|pair| {
                    pair[0].sequence > pair[1].sequence && pair[0].age_ms <= pair[1].age_ms
                })
                && history.events.iter().all(|e| {
                    e.source.0 != 0
                        && e.source <= e.sequence
                        && e.group > 0
                        && e.reason.is_some() == matches!(e.change, ReporterChange::Release {})
                })
                && history.active.as_ref().is_none_or(|a| {
                    history.foreground.is_none_or(|group| group == a.group)
                        && history.events.first().is_some_and(|e| {
                            e.reason.is_none() && e.source == a.source && e.group == a.group
                        })
                }) =>
        {
            print_private(&history)
        }
        Outcome::Refused(reason) => print_outcome(Outcome::Refused(reason)),
        _ => Err(invalid()),
    }
}

pub(super) fn caller(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [flag] = args else { return Err(invalid()) };
    match flag.as_str() {
        "--caller" => {
            let location = placements::caller(client)?;
            return inspect(client, location.target);
        }
        "--stdin" => (),
        _ => return Err(invalid()),
    }
    if !client.supports("program.report") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let update: ReporterUpdate = match bounded_request(8192) {
        Ok(update) => update,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    let target = placements::caller(client)?.target;
    if update.target != target {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let after = update.after;
    let source = update.source;
    let action = Action::Report {
        pid: std::process::id(),
        update: Box::new(update),
    };
    match client.request(action)? {
        Outcome::Reported {
            target: actual,
            sequence,
            source: accepted,
        } if actual == target
            && after.next() == Ok(sequence)
            && accepted == source.unwrap_or(sequence) =>
        {
            print_private(
                &serde_json::json!({"target":target, "sequence":sequence, "source":accepted}),
            )
        }
        Outcome::Refused(reason) => print_outcome(Outcome::Refused(reason)),
        _ => Err(invalid()),
    }
}
