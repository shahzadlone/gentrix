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

#[derive(Clone, Copy, Serialize)]
enum Project {
    #[serde(rename = "unbound")]
    Unbound,
    #[serde(untagged)]
    Bound(ProjectId),
}

#[derive(Serialize)]
struct Coverage {
    instance: Instance,
    revision: Revision,
    space: Option<SpaceId>,
    #[serde(skip_serializing_if = "Option::is_none")]
    state: Option<content::State>,
    #[serde(skip_serializing_if = "Option::is_none")]
    project: Option<Project>,
    eligible: usize,
    scanned: usize,
    evicted: usize,
    unavailable: usize,
    limited: bool,
    results: Vec<Destination>,
}

pub(crate) fn blocked(client: &mut Client, selector: &str, args: &[String]) -> io::Result<()> {
    // A positional space is a union, not a scan filter: include every pane
    // there without inspection, plus reported blocks from elsewhere.
    let include = if selector == "--open" {
        None
    } else {
        Some(selector.parse().map_err(io::Error::other)?)
    };
    let (project, args) = match args {
        [flag, value, rest @ ..] if include.is_none() && flag == "--project" => {
            let filter = if value == "unbound" {
                Project::Unbound
            } else {
                Project::Bound(value.parse().map_err(io::Error::other)?)
            };
            (Some(filter), rest)
        }
        _ => (None, args),
    };
    let mut scope = content::Scope::placement(args)?;
    if scope.tab.is_some() || scope.state.is_some() || (include.is_some() && scope.space.is_some())
    {
        return Err(invalid());
    }
    if include.is_none() {
        scope.state = Some(content::State::Open);
    }
    if !client.supports("program.blocked") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let (layout, _) = tabs::tabs(client)?;
    if let Err(reason) = scope.validate(&layout) {
        return print_outcome(Outcome::Refused(reason));
    }
    if include.is_some_and(|id| !gentrix_core::layout::has_space(&layout, id)) {
        return print_outcome(Outcome::Refused(Refusal::Missing));
    }
    let tasks: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b)).collect();
    let mut report = Coverage {
        instance: layout.instance,
        revision: layout.revision,
        space: include.or(scope.space),
        state: scope.state,
        project,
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
    for (tab, location, state) in scope.tabs(&layout) {
        let local = include == Some(location);
        if !local && state == content::State::Ended {
            continue;
        }
        for target in tab.targets() {
            let binding = tasks.get(&target.run).ok_or_else(invalid)?;
            if project.is_some_and(|filter| match filter {
                Project::Unbound => binding.project.is_some(),
                Project::Bound(id) => binding.project != Some(id),
            }) {
                continue;
            }
            let blocked = if local {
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
                task: binding.task,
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
