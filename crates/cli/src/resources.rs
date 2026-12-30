use super::*;
use serde::Serialize;
use std::collections::HashMap;

#[derive(Serialize)]
struct Report {
    instance: Instance,
    revision: Revision,
    incomplete: bool,
    memory: Option<Box<MemorySample>>,
    tasks: Vec<Task>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Task {
    task: TaskId,
    target: Target,
    space: SpaceId,
    tab: TabId,
    tab_revision: Revision,
    state: &'static str,
    #[serde(flatten)]
    observation: Observation,
}

#[derive(Serialize)]
#[serde(untagged)]
enum Observation {
    Available {
        exit: Option<i32>,
        eof: bool,
        sample: ResourceSample,
        #[serde(flatten)]
        totals: Totals,
        retention: Option<Retained>,
    },
    Unavailable {
        unavailable: &'static str,
        incomplete: bool,
    },
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Totals {
    processes: usize,
    incomplete: bool,
    cpu_ticks: Option<Revision>,
    resident_bytes: Option<Revision>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Retained {
    frame: Revision,
    history_rows: u32,
    history_gap: bool,
    alternate: bool,
    encoded_bytes: u32,
}

// Partial walks can still describe the processes actually seen. Never turn a
// missing counter into a zero, or an empty partial walk into proof of exit.
fn totals(processes: &[ProcessInfo], incomplete: bool, page_bytes: u32) -> Totals {
    let mut count = 0;
    let mut ticks = Some(0_u64);
    let mut pages = Some(0_u64);
    for process in processes {
        if matches!(process.state.as_str(), "Z" | "X" | "x") {
            continue;
        }
        count += 1;
        let Some(usage) = &process.usage else {
            ticks = None;
            pages = None;
            continue;
        };
        ticks = ticks.and_then(|n| {
            n.checked_add(usage.user_ticks.0)?
                .checked_add(usage.system_ticks.0)
        });
        pages = pages.and_then(|n| n.checked_add(usage.resident_pages.0));
    }
    if count == 0 && incomplete {
        ticks = None;
        pages = None;
    }
    let bytes = pages.and_then(|n| n.checked_mul(u64::from(page_bytes)));
    Totals {
        processes: count,
        incomplete: incomplete || ticks.is_none() || bytes.is_none(),
        cpu_ticks: ticks.map(Revision),
        resident_bytes: bytes.map(Revision),
    }
}

fn validate(sample: &Retention, target: Target) -> io::Result<()> {
    if sample.target != target {
        return Err(io::Error::other("Stale retention target"));
    }
    if sample.cached_frame.is_some_and(|f| f > sample.frame)
        || sample.cached_frame.is_some() != (sample.encoded_bytes > 0)
    {
        return Err(invalid());
    }
    Ok(())
}

pub(super) fn inspect(client: &mut Client, target: Target, args: &[String]) -> io::Result<()> {
    let actions = match args {
        [] => false,
        [flag] if flag == "--actions" => true,
        _ => return Err(invalid()),
    };
    let Outcome::Retention(sample) = tabs::checked(client, Action::Retention { target })? else {
        return Err(invalid());
    };
    validate(&sample, target)?;
    if actions {
        #[derive(Serialize)]
        #[serde(rename_all = "camelCase")]
        struct Inspection {
            #[serde(flatten)]
            sample: Retention,
            release_supported: bool,
        }
        let summary = Inspection {
            sample,
            release_supported: client.supports("viewport.release"),
        };
        println!("{}", serde_json::to_string(&summary)?);
    } else {
        println!("{}", serde_json::to_string(&sample)?);
    }
    Ok(())
}

fn retention(client: &mut Client, target: Target) -> io::Result<Option<Retained>> {
    let sample = match client.request(Action::Retention { target })? {
        Outcome::Retention(sample) => sample,
        Outcome::Refused(
            Refusal::Unsupported | Refusal::Busy | Refusal::Offline | Refusal::Unknown,
        ) => return Ok(None),
        Outcome::Refused(reason) => return Err(io::Error::other(format!("{reason:?}"))),
        _ => return Err(invalid()),
    };
    validate(&sample, target)?;
    Ok(Some(Retained {
        frame: sample.frame,
        history_rows: sample.history_rows,
        history_gap: sample.history_gap,
        alternate: sample.alternate,
        encoded_bytes: sample.encoded_bytes,
    }))
}

pub(super) fn read_memory(
    client: &mut Client,
    target: Option<Target>,
) -> io::Result<Box<MemorySample>> {
    let Outcome::Memory(sample) = tabs::checked(client, Action::Memory { target })? else {
        return Err(invalid());
    };
    if sample.instance != client.instance()
        || sample.target != target
        || sample.start_ms > sample.end_ms
        || sample.leader_exited.is_some() != target.is_some()
        || (sample.leader_exited == Some(true) && sample.scope.is_some())
    {
        return Err(invalid());
    }
    Ok(sample)
}

pub(super) fn alerts(client: &mut Client, args: &[String]) -> io::Result<()> {
    let after = match args {
        [] => None,
        [flag, value] if flag == "--after" => {
            let number: u64 = value.parse().map_err(|_| invalid())?;
            if number == 0 || number.to_string() != *value {
                return Err(invalid());
            }
            Some(Revision(number))
        }
        _ => return Err(invalid()),
    };
    let report = match client.wait_pressure(after, &io::stdout())? {
        Outcome::PressureAlerts(report) => report,
        Outcome::Refused(reason) => return print_outcome(Outcome::Refused(reason)),
        _ => return Err(invalid()),
    };
    if report.instance != client.instance() || report.revision <= after.unwrap_or_default() {
        return Err(invalid());
    }
    let mut out = io::stdout().lock();
    serde_json::to_writer(&mut out, &report)?;
    writeln!(out)
}

pub(super) fn pressure(client: &mut Client, target: Option<Target>) -> io::Result<()> {
    let Outcome::Pressure(report) = tabs::checked(client, Action::Pressure { target })? else {
        return Err(invalid());
    };
    if report.instance != client.instance()
        || report.target != target
        || report.start_ms > report.end_ms
    {
        return Err(invalid());
    }
    let mut out = io::stdout().lock();
    serde_json::to_writer(&mut out, &report)?;
    writeln!(out)
}

pub(super) fn memory(client: &mut Client, target: Option<Target>) -> io::Result<()> {
    let sample = read_memory(client, target)?;
    let mut out = io::stdout().lock();
    serde_json::to_writer(&mut out, &sample)?;
    writeln!(out)
}

pub(super) fn run(client: &mut Client) -> io::Result<()> {
    if !client.supports("run.resources") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let (layout, mut observed) = tabs::tabs(client)?;
    if layout.instance != client.instance() {
        return Err(io::Error::other("Stale keeper"));
    }
    // Validates the MAX_PANES bound including removals, and uniqueness of
    // targets and bindings. Legacy layouts without bindings cannot be joined.
    gentrix_core::layout::validate(&layout).map_err(|e| io::Error::other(format!("{e:?}")))?;
    let bindings: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b.task)).collect();
    let mut report = Report {
        instance: layout.instance,
        revision: layout.revision,
        incomplete: false,
        memory: None,
        tasks: Vec::with_capacity(bindings.len()),
    };
    let retain = client.supports("pane.retention");
    let mut observe = |target: Target, space, tab, tab_revision, state| -> io::Result<()> {
        let task = *bindings.get(&target.run).ok_or_else(invalid)?;
        let tree = match client.request(Action::Resources { target })? {
            Outcome::Processes(tree) => tree,
            Outcome::Refused(Refusal::Offline) => {
                report.incomplete = true;
                report.tasks.push(Task {
                    task,
                    target,
                    space,
                    tab,
                    tab_revision,
                    state,
                    observation: Observation::Unavailable {
                        unavailable: "owner",
                        incomplete: true,
                    },
                });
                return Ok(());
            }
            Outcome::Refused(reason) => return Err(io::Error::other(format!("{reason:?}"))),
            _ => return Err(invalid()),
        };
        if tree.status.target != target {
            return Err(io::Error::other("Stale resource target"));
        }
        let sample = tree.sample.ok_or_else(invalid)?;
        if sample.start_ms < observed
            || sample.end_ms < sample.start_ms
            || sample.ticks_per_second == 0
            || sample.page_bytes == 0
        {
            return Err(invalid());
        }
        observed = sample.end_ms;
        let totals = totals(&tree.processes, tree.incomplete, sample.page_bytes);
        report.incomplete |= totals.incomplete;
        report.tasks.push(Task {
            task,
            target,
            space,
            tab,
            tab_revision,
            state,
            observation: Observation::Available {
                exit: tree.status.exit,
                eof: tree.status.eof,
                sample,
                totals,
                retention: if retain {
                    retention(client, target)?
                } else {
                    None
                },
            },
        });
        Ok(())
    };
    for tab in &layout.tabs {
        let state = if tab.end.is_some() {
            "ended"
        } else if tab.hold.is_some() {
            "parked"
        } else {
            "open"
        };
        let space = tab.space.unwrap_or(layout.space);
        for target in tab.targets() {
            observe(target, space, tab.id, tab.revision, state)?;
        }
    }
    for pane in &layout.closed {
        observe(pane.target, pane.space, pane.tab, pane.revision, "removed")?;
    }

    if client.supports("run.memory") {
        let sample = read_memory(client, None)?;
        if sample.start_ms < observed {
            return Err(invalid());
        }
        observed = sample.end_ms;
        report.memory = Some(sample);
    }

    // Hold back the entire report until the exact layout (including its
    // instance and revision) is confirmed on the same connection.
    let (current, now) = tabs::tabs(client)?;
    if current != layout || now < observed {
        return Err(io::Error::other(
            "Stale resource scan; inspect the desk again",
        ));
    }
    let mut out = io::stdout().lock();
    serde_json::to_writer(&mut out, &report)?;
    writeln!(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn process(state: &str, user: u64, system: u64, pages: u64) -> ProcessInfo {
        ProcessInfo {
            pid: 1,
            parent: 0,
            group: 1,
            session: 1,
            started_ticks: Revision(1),
            executable: None,
            state: state.into(),
            usage: Some(ProcessUsage {
                user_ticks: Revision(user),
                system_ticks: Revision(system),
                resident_pages: Revision(pages),
            }),
        }
    }

    #[test]
    fn overflow_only_invalidates_the_affected_counter() {
        let cpu = totals(&[process("R", u64::MAX, 1, 2)], false, 4096);
        assert!(cpu.incomplete);
        assert_eq!(cpu.cpu_ticks, None);
        assert_eq!(cpu.resident_bytes, Some(Revision(8192)));
        let rss = totals(&[process("S", 3, 2, u64::MAX)], false, 4096);
        assert!(rss.incomplete);
        assert_eq!(rss.cpu_ticks, Some(Revision(5)));
        assert_eq!(rss.resident_bytes, None);
    }

    #[test]
    fn partial_walk_excludes_dead_processes_but_counts_missing_usage() {
        let mut rows = [process("Z", 4, 5, 6), process("S", 3, 2, 1)];
        let seen = totals(&rows, true, 4096);
        assert!(seen.incomplete);
        assert_eq!(seen.processes, 1);
        assert_eq!(seen.cpu_ticks, Some(Revision(5)));
        assert_eq!(seen.resident_bytes, Some(Revision(4096)));
        rows[1].usage = None;
        let missing = totals(&rows, false, 4096);
        assert!(missing.incomplete);
        assert_eq!(missing.processes, 1);
        assert_eq!(missing.cpu_ticks, None);
        assert_eq!(missing.resident_bytes, None);
    }
}
