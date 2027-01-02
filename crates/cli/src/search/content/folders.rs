//! Explicit private read. Keep all samples local until the layout pin is rechecked.
use super::*;

#[derive(Serialize)]
struct Hit {
    #[serde(flatten)]
    folders: folder::Sample,
    tab: TabId,
    space: SpaceId,
    parked: bool,
    ended: bool,
}

#[derive(Serialize)]
struct Report {
    instance: Instance,
    revision: Revision,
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
    let (stdin, args) = match args {
        [flag, rest @ ..] if flag == "--stdin" => (true, rest),
        _ => (false, args),
    };
    let scope = Scope::parse(args)?;
    if scope.marked.is_some() || scope.recent != 0 {
        return Err(invalid());
    }
    if !client.supports("run.folders") || !client.supports("tab.inspect") {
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
    let tasks: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b.task)).collect();
    let mut report = Report {
        instance: layout.instance,
        revision: layout.revision,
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
    for (tab, space, _) in scope.tabs(&layout) {
        report.eligible += 1 + tab.splits.len();
        for target in tab.targets() {
            if report.scanned == 64 || Instant::now() >= deadline {
                break;
            }
            let task = *tasks.get(&target.run).ok_or_else(invalid)?;
            let folders = match folder::sample(client, task, target)? {
                Ok(sample) => sample,
                Err(reason) => return print_outcome(Outcome::Refused(reason)),
            };
            report.scanned += 1;
            report.unavailable += usize::from(folders.unavailable());
            if query.as_ref().is_some_and(|q| !folders.matches(q)) {
                continue;
            }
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
