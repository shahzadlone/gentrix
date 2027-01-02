pub(super) mod disposition;
mod explain;
use super::*;

pub(super) fn cursor(value: &str) -> io::Result<EventCursor> {
    let mut fields = value.split(':');
    let keeper = fields
        .next()
        .ok_or_else(invalid)?
        .parse()
        .map_err(io::Error::other)?;
    let counter = fields.next().ok_or_else(invalid)?;
    let sequence = Revision(counter.parse().map_err(|_| invalid())?);
    let tab = fields
        .next()
        .map(str::parse)
        .transpose()
        .map_err(io::Error::other)?;
    if fields.next().is_some() || sequence.0.to_string() != counter {
        return Err(invalid());
    }
    Ok(EventCursor {
        keeper,
        sequence,
        tab,
    })
}

pub(super) fn observe(client: &mut Client, tab: Option<TabId>) -> io::Result<Box<Observation>> {
    let snapshot = match client.request(Action::Observe { tab })? {
        Outcome::Observation(snapshot) => snapshot,
        Outcome::Refused(Refusal::Missing) => {
            return Err(io::Error::new(io::ErrorKind::NotFound, "Missing"));
        }
        Outcome::Refused(reason) => return Err(io::Error::other(format!("{reason:?}"))),
        _ => return Err(invalid()),
    };
    if snapshot.layout.instance != client.instance()
        || snapshot.cursor.keeper != client.instance().keeper
        || snapshot.cursor.tab != tab
    {
        return Err(invalid());
    }
    Ok(snapshot)
}

// Tab-filtered cursors can advance over unrelated events. A global page
// must account for every sequence through its resume point, even if empty.
fn validate(after: EventCursor, cursor: EventCursor, events: &[Event]) -> Result<(), Refusal> {
    if cursor.keeper != after.keeper || cursor.tab != after.tab {
        return Err(Refusal::Stale);
    }
    if cursor.sequence < after.sequence || events.len() > 64 {
        return Err(Refusal::Gap);
    }
    let mut previous = after.sequence;
    for event in events {
        if event.sequence <= previous
            || event.sequence > cursor.sequence
            || (after.tab.is_some() && after.tab != event.tab)
            || (after.tab.is_none() && previous.next()? != event.sequence)
        {
            return Err(Refusal::Gap);
        }
        if let Activity::Opened { program, .. } | Activity::Program(program) = event.activity
            && program.target.instance.keeper != cursor.keeper
        {
            return Err(Refusal::Stale);
        }
        previous = event.sequence;
    }
    if after.tab.is_none() && previous != cursor.sequence {
        return Err(Refusal::Gap);
    }
    Ok(())
}

fn next(
    client: &mut Client,
    mut after: EventCursor,
    millis: Option<u32>,
    explain: bool,
) -> io::Result<(EventCursor, Vec<Event>)> {
    let refusal = loop {
        let outcome = match millis {
            Some(millis) => client.wait_bounded(Action::Events { after, millis }, &io::stdout())?,
            None => client.wait_events(after, &io::stdout())?,
        };
        match outcome {
            Outcome::Events { cursor, events } => {
                if let Err(reason) = validate(after, cursor, &events) {
                    break reason;
                }
                if millis.is_some() || !events.is_empty() {
                    return Ok((cursor, events));
                }
                after = cursor;
            }
            Outcome::Refused(reason) => break reason,
            _ => return Err(invalid()),
        }
    };
    if refusal == Refusal::Missing
        && let Some(tab) = after.tab
    {
        return Err(missing_tab(client, tab, explain));
    }
    if explain {
        report_refusal(refusal);
    }
    Err(io::Error::other(format!("{refusal:?}")))
}

pub fn read(client: &mut Client, args: &[String], typed: bool) -> io::Result<()> {
    let (args, explain) = match args {
        [args @ .., flag] if flag == "--explain" => (args, true),
        _ => (args, false),
    };
    // JSON observe requests always return one answer with a continuation.
    let (args, follow) = match args {
        [args @ .., flag] if !typed && flag == "--follow" => (args, true),
        _ => (args, false),
    };
    if explain && !follow && args.first().is_none_or(|s| s != "--after") {
        return Err(invalid());
    }
    let personal = !typed && !follow && matches!(args, [flag] if flag == "--personal");
    let mut wait_ms = Some(0);
    let (mut cursor, mut snapshot, mut events) = match if personal { &[] } else { args } {
        [] => {
            let cut = observe(client, None)?;
            (cut.cursor, Some(cut), Vec::new())
        }
        [flag, id] if flag == "--tab" => {
            let cut = snapshot(
                client,
                Some(id.parse().map_err(io::Error::other)?),
                typed || follow,
            )?;
            (cut.cursor, Some(cut), Vec::new())
        }
        [flag, key, rest @ ..] if flag == "--after" => {
            let millis = match rest {
                [] if follow => None,
                _ if follow => return Err(invalid()),
                [] => Some(0),
                [option, value] if option == "--wait" => {
                    Some(value.parse().map_err(|_| invalid())?)
                }
                [option] if option == "--wait-change" => None,
                _ => return Err(invalid()),
            };
            wait_ms = millis;
            let (cursor, events) = next(client, cursor(key)?, millis, explain || follow)?;
            (cursor, None, events)
        }
        _ => return Err(invalid()),
    };
    #[derive(serde::Serialize)]
    struct Page<'a> {
        resume: &'a str,
        #[serde(skip_serializing_if = "Option::is_none")]
        next: Option<describe::observe::Request<'a>>,
        snapshot: Option<Box<Observation>>,
        events: Vec<Event>,
        #[serde(skip_serializing_if = "Option::is_none")]
        disposition: Option<Option<disposition::Book>>,
        #[serde(skip_serializing_if = "Option::is_none")]
        explanations: Option<Vec<explain::Explanation>>,
    }
    let receipts = explain && client.supports("operation.receipt");
    let mut resume = String::with_capacity(86);
    loop {
        use std::fmt::Write as _;
        resume.clear();
        write!(resume, "{}:{}", cursor.keeper, cursor.sequence.0).unwrap();
        if let Some(tab) = cursor.tab {
            write!(resume, ":{tab}").unwrap();
        }
        // Stop at the source transfer even on keepers which don't refuse a
        // subsequent quiet read. A destination or host subscription lives on.
        let retire = follow && cursor.tab.is_some_and(|tab| events.iter().any(|event| {
            matches!(event.activity, Activity::Transferred {source, retired: true, ..} if source.tab == tab)
        }));
        let explanations = (explain && snapshot.is_none()).then(|| {
            events
                .iter()
                .map(|e| explain::describe(client.instance(), e, receipts))
                .collect()
        });
        let mut out = io::stdout().lock();
        serde_json::to_writer(
            &mut out,
            &Page {
                resume: &resume,
                next: typed.then(|| {
                    describe::observe::continuation(client.instance(), cursor.tab, &resume, wait_ms)
                }),
                disposition: snapshot
                    .as_deref()
                    .filter(|_| personal)
                    .map(disposition::project),
                snapshot,
                events,
                explanations,
            },
        )?;
        writeln!(out)?;
        out.flush()?;
        drop(out);
        if !follow {
            return Ok(());
        }
        if retire {
            return Err(retired(true));
        }
        // No local queue: only ask for the next page once the current line
        // is delivered. A lagging reader gets Gap, never a silent rebase.
        snapshot = None;
        (cursor, events) = next(client, cursor, None, true)?;
    }
}

// Retirement is a CLI conclusion from a transfer or a retained tab version,
// not a new keeper refusal and never a successful close observation.
fn retired(report: bool) -> io::Error {
    if report {
        println!("{}", serde_json::json!({"refused":"retired"}));
    }
    io::Error::other("Tab retired by a pane transfer, not ended")
}

// Missing is a wire refusal, not by itself evidence of retirement. Only the
// original keeper's retained layout can distinguish a transferred last pane.
fn missing_tab(client: &mut Client, tab: TabId, report: bool) -> io::Error {
    if client.supports("pane.transfer")
        && let Ok((layout, _)) = tabs::tabs(client)
        && layout.instance == client.instance()
        && layout.retired.iter().flatten().any(|t| t.tab == tab)
    {
        return retired(report);
    }
    if report {
        report_refusal(Refusal::Missing);
    }
    io::Error::new(io::ErrorKind::NotFound, "Missing")
}

fn snapshot(client: &mut Client, tab: Option<TabId>, report: bool) -> io::Result<Box<Observation>> {
    observe(client, tab).map_err(|err| match tab {
        Some(id) if err.kind() == io::ErrorKind::NotFound => missing_tab(client, id, report),
        _ => err,
    })
}

// Resolve from the same cut as the cursor, including removed jobs. A label
// is not an identity and a tab that once held a pane may no longer exist.
fn close_target(snapshot: &Observation, selection: Selector, report: bool) -> io::Result<Target> {
    let missing = || {
        if report {
            report_refusal(Refusal::Missing);
        }
        io::Error::other("Missing pane or task")
    };
    let mut targets = snapshot.programs.iter().map(|p| p.target);
    match selection {
        Selector::Pane(id) => targets.find(|t| t.pane == id),
        Selector::Task(id) => {
            let binding = snapshot
                .layout
                .tasks
                .iter()
                .find(|b| b.task == id)
                .ok_or_else(missing)?;
            targets.find(|t| t.run == binding.run)
        }
        Selector::Purpose(_) => return Err(invalid()),
    }
    .ok_or_else(missing)
}

#[derive(serde::Serialize)]
#[serde(rename_all = "lowercase")]
enum Closure {
    Removed,
    Ended,
}

pub fn wait_close(
    client: &mut Client,
    args: &[String],
    report: bool,
    pinned: bool,
) -> io::Result<()> {
    let (filter, selection, secs) = match args {
        [tab, secs] => (
            Some(tab.parse::<TabId>().map_err(io::Error::other)?),
            None,
            secs,
        ),
        [flag, id, secs, options @ ..] if flag == "--pane" => {
            if !client.supports("pane.close") {
                if report {
                    report_refusal(Refusal::Unsupported);
                }
                return Err(io::Error::other("Unsupported: pane.close"));
            }
            (None, Some((id, options)), secs)
        }
        _ => return Err(invalid()),
    };
    let timeout = Duration::from_secs(secs.parse::<u32>().map_err(|_| invalid())?.into());
    let selection = if let Some((id, options)) = selection {
        if let Some(value) = id.strip_prefix("operation:") {
            if !report || !pinned {
                return Err(invalid());
            }
            let opened = program_wait::published(client, value.parse().map_err(io::Error::other)?)
                .inspect_err(report_wait_error)?;
            Some((Selector::Pane(opened.pane), Some(opened), options))
        } else {
            Some((selector(id, false)?, None, options))
        }
    } else {
        None
    };
    let start = Instant::now();
    // A pane can move out of its original tab while waiting. Follow the global
    // cursor from the same cut; a retired source is not a closed pane.
    let snapshot = snapshot(client, filter, report)?;
    let mut after = snapshot.cursor;
    let target = if let Some((selection, opened, options)) = selection {
        let target = close_target(&snapshot, selection, report)?;
        if let Some(opened) = opened {
            require_target(target, opened, report)?;
        }
        if !check_pin(target, options, report)?.is_empty() {
            return Err(invalid());
        }
        Some(target)
    } else {
        None
    };
    let pane = target.map(|t| t.pane);
    // Keep the first closing action with its operation. A removed pane's
    // former tab can subsequently end or retire without changing that fact.
    let (mut tab, mut closed) = if let Some(c) = snapshot
        .layout
        .closed
        .iter()
        .find(|c| Some(c.target) == target)
    {
        (c.tab, Some((Closure::Removed, c.operation)))
    } else {
        let member = snapshot
            .layout
            .tabs
            .iter()
            .find(|t| match target {
                Some(target) => t.targets().any(|p| p == target),
                None => Some(t.id) == filter,
            })
            .ok_or_else(|| io::Error::other("Missing pane or tab"))?;
        (member.id, member.end.map(|op| (Closure::Ended, op)))
    };
    drop(snapshot);
    while closed.is_none() {
        let remaining = timeout.saturating_sub(start.elapsed());
        if remaining.is_zero() {
            if report {
                break;
            }
            return Err(io::ErrorKind::TimedOut.into());
        }
        let (cursor, events) = next(
            client,
            after,
            Some(remaining.as_millis().clamp(1, 5000) as u32),
            report,
        )?;
        after = cursor;
        for event in events {
            match event.activity {
                Activity::Transferred {
                    source,
                    retired: true,
                    ..
                } if pane.is_none() && source.tab == tab => return Err(retired(report)),
                Activity::Transferred {
                    pane: moved,
                    destination,
                    ..
                } if Some(moved) == pane => {
                    tab = destination.tab;
                }
                Activity::Closed {
                    operation,
                    pane: removed,
                    ..
                } if Some(removed) == pane && event.tab == Some(tab) => {
                    closed = Some((Closure::Removed, operation));
                    break;
                }
                Activity::Changed {
                    operation,
                    ended: true,
                    ..
                } if event.tab == Some(tab) => {
                    closed = Some((Closure::Ended, operation));
                    break;
                }
                _ => {}
            }
        }
    }
    let (closure, end) = closed.unzip();
    if report {
        let until = if pane.is_some() { "pane" } else { "tab" };
        let instance = client.instance();
        let mut result = serde_json::json!({"until":until,"observed":end.is_some(),"target":target,
            "instance":instance,"tab":tab,"operation":end,"closure":closure});
        if let Some(op) = end
            && client.supports("operation.receipt")
        {
            result["receipt"] = serde_json::json!(describe::observe::receipt(instance, op));
        }
        println!("{result}");
    } else if let Some(pane) = pane {
        println!(
            "{}",
            serde_json::json!({"pane":pane,"tab":tab,"closed":end})
        );
    } else {
        println!("{}", serde_json::json!({"tab":tab,"end":end}));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn global_watch_cannot_consume_a_hole_duplicate_or_reordered_event() {
        let cursor = |n| EventCursor {
            keeper: KeeperId::new(1).unwrap(),
            sequence: Revision(n),
            tab: None,
        };
        let event = |n| Event {
            sequence: Revision(n),
            tab: None,
            activity: Activity::SpaceCreated {
                operation: OperationId::new(n as u128).unwrap(),
                space: SpaceId::new(1).unwrap(),
            },
        };
        for page in [
            &[][..],
            &[event(3)],
            &[event(2)],
            &[event(3), event(2)],
            &[event(2), event(2), event(3)],
        ] {
            assert_eq!(validate(cursor(1), cursor(3), page), Err(Refusal::Gap));
        }
        assert_eq!(
            validate(cursor(1), cursor(3), &[event(2), event(3)]),
            Ok(())
        );
        let scoped = |n| EventCursor {
            tab: TabId::new(2),
            ..cursor(n)
        };
        assert_eq!(validate(scoped(1), scoped(3), &[]), Ok(()));
        assert_eq!(
            validate(scoped(1), scoped(3), &[event(2)]),
            Err(Refusal::Gap)
        );
        assert_eq!(validate(cursor(1), scoped(3), &[]), Err(Refusal::Stale));
    }
}
