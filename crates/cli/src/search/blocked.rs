use super::*;

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Destination {
    task: TaskId,
    space: SpaceId,
    tab: TabId,
    target: Target,
    blocked: Option<Claim>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Claim {
    frame: Revision,
    count: usize,
    newest_age_ms: u64,
    evicted: bool,
}

#[derive(Serialize)]
struct Coverage {
    instance: Instance,
    revision: Revision,
    space: SpaceId,
    eligible: usize,
    scanned: usize,
    evicted: usize,
    unavailable: usize,
    limited: bool,
    results: Vec<Destination>,
}

pub(crate) fn blocked(client: &mut Client, space: &str, args: &[String]) -> io::Result<()> {
    let space = space.parse().map_err(io::Error::other)?;
    let revision = match args {
        [] => None,
        [flag, value] if flag == "--layout" => {
            let n = value.parse::<u64>().map_err(|_| invalid())?;
            if n.to_string() != *value {
                return Err(invalid());
            }
            Some(Revision(n))
        }
        _ => return Err(invalid()),
    };
    if !client.supports("program.blocked") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let (layout, _) = tabs::tabs(client)?;
    if revision.is_some_and(|r| r != layout.revision) {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    if !gentrix_core::layout::has_space(&layout, space) {
        return print_outcome(Outcome::Refused(Refusal::Missing));
    }
    let tasks: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b.task)).collect();
    let mut report = Coverage {
        instance: layout.instance,
        revision: layout.revision,
        space,
        eligible: 0,
        scanned: 0,
        evicted: 0,
        unavailable: 0,
        limited: false,
        results: Vec::new(),
    };
    // Keep every local match even when the budget expires mid-walk. Only
    // outside, non-ended tasks participate in the coverage denominator.
    let deadline = Instant::now() + Duration::from_secs(3);
    for tab in &layout.tabs {
        let location = tab.space.unwrap_or(layout.space);
        if location != space && tab.end.is_some() {
            continue;
        }
        for target in tab.targets() {
            let blocked = if location == space {
                None
            } else {
                report.eligible += 1;
                if Instant::now() >= deadline {
                    report.limited = true;
                    continue;
                }
                let sample = match client.request(Action::BlockedReports { target })? {
                    Outcome::BlockedReports(s) if s.target == target => s,
                    Outcome::Refused(Refusal::Offline | Refusal::Busy | Refusal::Exhausted) => {
                        report.unavailable += 1;
                        continue;
                    }
                    Outcome::Refused(reason) => return print_outcome(Outcome::Refused(reason)),
                    _ => return Err(invalid()),
                };
                if sample.count > REPORT_LIMIT
                    || sample.newest_age_ms.is_some() != (sample.count > 0)
                {
                    return Err(invalid());
                }
                report.scanned += 1;
                report.evicted += usize::from(sample.evicted);
                let Some(newest_age_ms) = sample.newest_age_ms else {
                    continue;
                };
                Some(Claim {
                    frame: sample.frame,
                    count: sample.count,
                    newest_age_ms,
                    evicted: sample.evicted,
                })
            };
            report.results.push(Destination {
                task: *tasks.get(&target.run).ok_or_else(invalid)?,
                space: location,
                tab: tab.id,
                target,
                blocked,
            });
        }
    }
    let (after, _) = tabs::tabs(client)?;
    if after.instance != layout.instance || after.revision != layout.revision {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    print(&report)
}
