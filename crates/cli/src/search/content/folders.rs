//! Explicit private read. Keep all samples local until the layout pin is rechecked.
use super::*;

#[derive(Serialize)]
struct Hit {
    #[serde(flatten)]
    folders: Paths,
    tab: TabId,
    space: SpaceId,
    parked: bool,
    ended: bool,
}

#[derive(Serialize)]
#[serde(untagged)]
enum Paths {
    Processes(folder::Sample),
    Scratch {
        task: TaskId,
        target: Target,
        starting: String,
        operation: OperationId,
    },
}

#[derive(Serialize)]
struct Report<'a> {
    instance: Instance,
    revision: Revision,
    #[serde(skip_serializing_if = "Option::is_none")]
    projects: Option<&'a [ProjectFilter]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    host: Option<String>,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    scratch: bool,
    space: Option<SpaceId>,
    #[serde(skip_serializing_if = "Option::is_none")]
    tab: Option<TabId>,
    state: Option<State>,
    eligible: usize,
    scanned: usize,
    unavailable: usize,
    limited: bool,
    results: Vec<Hit>,
}

pub(crate) fn scan(client: &mut Client, args: &[String]) -> io::Result<()> {
    let (scratch, args) = match args {
        [flag, rest @ ..] if flag == "--scratch" => (true, rest),
        _ => (false, args),
    };
    let (stdin, args) = match args {
        [flag, rest @ ..] if flag == "--stdin" => (true, rest),
        _ => (false, args),
    };
    let scope = Scope::placement(args)?;
    if !client.supports(if scratch {
        "run.scratch"
    } else {
        "run.folders"
    }) || !client.supports("tab.inspect")
    {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let query = stdin.then(output::read_literal).transpose()?;
    let (layout, _) = tabs::tabs(client)?;
    if layout.instance != client.instance() {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    if let Err(reason) = scope.validate(&layout) {
        return print_outcome(Outcome::Refused(reason));
    }
    let tasks: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b)).collect();
    let mut report = Report {
        instance: layout.instance,
        revision: layout.revision,
        projects: scope.projects.as_deref(),
        scratch,
        host: scratch.then(local_name),
        space: scope.space,
        tab: scope.tab,
        state: scope.state,
        eligible: 0,
        scanned: 0,
        unavailable: 0,
        limited: false,
        results: Vec::new(),
    };
    let deadline = Instant::now() + Duration::from_secs(3);
    for (tab, space, _) in scope.tabs(&layout, &tasks) {
        for target in tab.targets() {
            let binding = tasks.get(&target.run).ok_or_else(invalid)?;
            if scratch && binding.project.is_some() {
                continue;
            }
            report.eligible += 1;
            if report.scanned == 64 || Instant::now() >= deadline {
                continue;
            }
            let task = binding.task;
            report.scanned += 1;
            let folders = if scratch {
                let folder = match scratch::origin(client, task, target) {
                    Ok(Some(origin)) => origin,
                    Ok(None) => continue,
                    Err(reason) => return print_outcome(Outcome::Refused(reason)),
                };
                if query
                    .as_ref()
                    .is_some_and(|q| !folder.starting.contains(q.as_str()))
                {
                    continue;
                }
                Paths::Scratch {
                    task,
                    target,
                    starting: folder.starting,
                    operation: folder.operation,
                }
            } else {
                let sample = match folder::sample(client, task, target)? {
                    Ok(sample) => sample,
                    Err(reason) => return print_outcome(Outcome::Refused(reason)),
                };
                report.unavailable += usize::from(sample.unavailable());
                if query.as_ref().is_some_and(|q| !sample.matches(q)) {
                    continue;
                }
                Paths::Processes(sample)
            };
            report.results.push(Hit {
                folders,
                tab: tab.id,
                space,
                parked: tab.hold.is_some(),
                ended: tab.end.is_some(),
            });
        }
    }
    report.limited = report.scanned < report.eligible;
    let (after, _) = tabs::tabs(client)?;
    if after.instance != layout.instance || after.revision != layout.revision {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    print_private(&report)
}
