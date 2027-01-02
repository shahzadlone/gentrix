use super::*;
use crate::checkout::branch::{self, Head};

#[derive(Serialize)]
struct Member {
    task: TaskId,
    target: Target,
    tab: TabId,
    space: SpaceId,
    parked: bool,
    ended: bool,
}

#[derive(Serialize)]
struct Match<'a> {
    project: ProjectId,
    root: &'a str,
    branch: String,
    tasks: Vec<Member>,
}

#[derive(Serialize)]
struct Report<'a> {
    instance: Instance,
    revision: Revision,
    #[serde(skip_serializing_if = "Option::is_none")]
    projects: Option<&'a [ProjectFilter]>,
    space: Option<SpaceId>,
    #[serde(skip_serializing_if = "Option::is_none")]
    tab: Option<TabId>,
    state: Option<content::State>,
    eligible: usize,
    named: usize,
    detached: usize,
    plain: usize,
    unavailable: usize,
    limited: bool,
    results: Vec<Match<'a>>,
}

pub(crate) fn branches(client: &mut Client, args: &[String]) -> io::Result<()> {
    let (query, args) = match args {
        [flag, value, rest @ ..] if flag == "--branch" => (value.to_lowercase(), rest),
        _ => (String::new(), args),
    };
    let scope = content::Scope::placement(args)?;
    if !client.supports("project.inspect") || !client.supports("tab.inspect") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let (layout, _) = tabs::tabs(client)?;
    if let Err(reason) = scope.validate(&layout) {
        return print_outcome(Outcome::Refused(reason));
    }
    // A project can own many splits and appear in several spaces. Read it
    // once, in first-visible-task order, without inspecting unrelated roots.
    let bindings: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b)).collect();
    let mut grouped = HashMap::<ProjectId, Vec<Member>>::new();
    let mut order = Vec::new();
    for (tab, place, _) in scope.tabs(&layout, &bindings) {
        for target in tab.targets() {
            let binding = bindings.get(&target.run).ok_or_else(invalid)?;
            let Some(id) = binding.project else { continue };
            let tasks = grouped.entry(id).or_insert_with(|| {
                order.push(id);
                Vec::new()
            });
            tasks.push(Member {
                task: binding.task,
                target,
                tab: tab.id,
                space: place,
                parked: tab.hold.is_some(),
                ended: tab.end.is_some(),
            });
        }
    }
    let mut report = Report {
        instance: layout.instance,
        revision: layout.revision,
        projects: scope.projects.as_deref(),
        space: scope.space,
        tab: scope.tab,
        state: scope.state,
        eligible: order.len(),
        named: 0,
        detached: 0,
        plain: 0,
        unavailable: 0,
        limited: false,
        results: Vec::new(),
    };
    let read_catalog = scope.projects.is_none() || !order.is_empty();
    let catalog = if read_catalog {
        projects::catalog(client)?
    } else {
        Vec::new()
    };
    let deadline = Instant::now() + Duration::from_secs(3);
    for id in order {
        if Instant::now() >= deadline {
            report.limited = true;
            break;
        }
        let project = catalog.iter().find(|p| p.id == id).ok_or_else(invalid)?;
        match branch::read(project) {
            Ok(Head::Branch(branch)) => {
                report.named += 1;
                if query.is_empty() || branch.to_lowercase().contains(&query) {
                    report.results.push(Match {
                        project: id,
                        root: &project.root,
                        branch,
                        tasks: grouped.remove(&id).unwrap(),
                    });
                }
            }
            Ok(Head::Detached) => report.detached += 1,
            Ok(Head::Plain) => report.plain += 1,
            Err(_) => report.unavailable += 1,
        }
    }
    // A project repair need not advance the layout revision.
    let changed = read_catalog && projects::catalog(client)? != catalog;
    let (cut, _) = tabs::tabs(client)?;
    if cut.instance != layout.instance || cut.revision != layout.revision || changed {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    print_private(&report)
}
