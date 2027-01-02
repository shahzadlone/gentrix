pub(super) mod discover;
pub(super) mod organization;
pub(super) mod workspace;
use super::*;
use gentrix_local::project;
use serde::Serializer;
use std::io::Write;

fn source(path: &str) -> io::Result<String> {
    if path.is_empty() {
        return Err(io::Error::other("Invalid"));
    }
    std::path::absolute(path)?
        .into_os_string()
        .into_string()
        .map_err(|_| io::Error::other("Invalid"))
}

pub fn review(client: &mut Client, path: &str) -> io::Result<()> {
    let action = Action::ReviewProject {
        path: source(path)?,
    };
    let Outcome::ProjectReview(review) = tabs::checked(client, action)? else {
        return Err(invalid());
    };
    println!("{}", serde_json::to_string(&review)?);
    Ok(())
}

pub fn add(client: &mut Client, path: &str, review: &str, options: &[String]) -> io::Result<()> {
    let (operation, []) = operation(options)? else {
        return Err(invalid());
    };
    let action = Action::AdoptProject {
        operation,
        path: source(path)?,
        review: review.into(),
    };
    eprintln!("operation {operation}");
    let Outcome::Adopted(project) = tabs::checked(client, action)? else {
        return Err(invalid());
    };
    println!("{}", project.id);
    Ok(())
}

// Path repair changes the catalog, not the layout. Review only the bindings
// which use this project, never infer membership from a working directory.
fn repair_impact(client: &mut Client, project: ProjectId) -> io::Result<serde_json::Value> {
    use serde_json::json;
    let (mut layout, _) = tabs::tabs(client)?;
    let mut interrupted = None;
    if layout.tabs.is_empty() && layout.spaces.is_empty() {
        match tabs::checked(client, Action::Saved {})? {
            Outcome::Saved(Some(prior)) if prior.layout.instance != client.instance() => {
                interrupted = Some(json!({"serial": prior.serial, "fallback": prior.fallback}));
                layout = prior.layout;
            }
            Outcome::Saved(Some(_)) => (layout, _) = tabs::tabs(client)?,
            Outcome::Saved(None) => (),
            _ => return Err(invalid()),
        }
    }
    gentrix_core::layout::validate(&layout).map_err(|_| invalid())?;
    let mut affected: std::collections::HashMap<_, _> = layout
        .tasks
        .iter()
        .filter(|b| b.project == Some(project))
        .map(|b| (b.run, b.task))
        .collect();
    let mut tasks = Vec::with_capacity(affected.len());
    let mut add = |target: Target, space: SpaceId, tab: TabId, revision: Revision, state: &str| {
        if let Some(task) = affected.remove(&target.run) {
            tasks.push(json!({"task":task,"target":target,"space":space,"tab":tab,"revision":revision,"state":state}));
        }
    };
    for tab in &layout.tabs {
        let state = if tab.end.is_some() {
            "ended"
        } else if tab.hold.is_some() {
            "parked"
        } else {
            "open"
        };
        for target in tab.targets() {
            add(
                target,
                tab.space.unwrap_or(layout.space),
                tab.id,
                tab.revision,
                state,
            );
        }
    }
    for closed in &layout.closed {
        add(
            closed.target,
            closed.space,
            closed.tab,
            closed.revision,
            "removed",
        );
    }
    if !affected.is_empty() || interrupted.is_none() && layout.instance != client.instance() {
        return Err(invalid());
    }
    Ok(
        json!({"project":project,"instance":layout.instance,"interrupted":interrupted,"tasks":tasks,
              "unaddressed":layout.tasks.is_empty() && !layout.tabs.is_empty()}),
    )
}

fn repair_token(change: &ProjectRelocation, scope: &str) -> io::Result<String> {
    let binding = project::files::hash(("gentrix.project.repair.v1", change, scope))
        .map_err(|_| invalid())?;
    Ok(format!("{binding}.{scope}"))
}

pub(super) fn repair(client: &mut Client, args: &[String]) -> io::Result<()> {
    if !client.supports("project.relocate")
        || !client.supports("tab.inspect")
        || !client.supports("layout.saved")
    {
        return Err(io::Error::other("Unsupported"));
    }
    let instance = client.instance();
    match args {
        [verb, id, path] if verb == "review" => {
            let project = id.parse().map_err(io::Error::other)?;
            let operation = Client::operation_id()?;
            let root = source(path)?;
            let action = Action::ReviewRelocation {
                operation,
                project,
                root: root.clone(),
            };
            let Outcome::RelocationReview(change) = tabs::checked(client, action)? else {
                return Err(invalid());
            };
            if change.operation != operation
                || change.instance != instance
                || change.project.id != project
                || change.root != root
                || !project::valid_relocation(&change)
            {
                return Err(invalid());
            }
            let impact = repair_impact(client, project)?;
            let scope = project::files::hash(&impact).map_err(|_| invalid())?;
            let review = repair_token(&change, &scope)?;
            print_private(&serde_json::json!({"request":change, "review":review, "impact":impact}))
        }
        [verb, review] if verb == "apply" => {
            let change: Box<ProjectRelocation> = project_file::text_request()
                .map_err(|reason| io::Error::other(format!("{reason:?}")))?;
            let stale = || io::Error::other("Stale");
            let (_, scope) = review.split_once('.').ok_or_else(stale)?;
            if change.instance != instance
                || !project::valid_relocation(&change)
                || repair_token(&change, scope)? != *review
            {
                return Err(stale());
            }
            let operation = change.operation;
            let impact = repair_impact(client, change.project.id)?;
            if project::files::hash(&impact).map_err(|_| invalid())? != scope {
                // A later split or park cannot invalidate a published receipt.
                // Never resubmit an old review to find out whether it succeeded.
                if client.supports("operation.receipt")
                    && let Outcome::ProjectRelocated(receipt) =
                        client.request(Action::Receipt { operation })?
                    && receipt == change
                {
                    return print_private(&receipt);
                }
                return Err(stale());
            }
            eprintln!(
                "operation {operation} · If unknown, inspect this ID before taking any further action."
            );
            let Outcome::ProjectRelocated(receipt) =
                tabs::checked(client, Action::RelocateProject(change))?
            else {
                return Err(io::Error::other("Unknown"));
            };
            if receipt.operation != operation || repair_token(&receipt, scope)? != *review {
                return Err(io::Error::other("Unknown"));
            }
            print_private(&receipt)
        }
        _ => Err(invalid()),
    }
}

pub(super) fn catalog(client: &mut Client) -> io::Result<Vec<Project>> {
    let Outcome::Projects(projects) = tabs::checked(client, Action::Projects {})? else {
        return Err(invalid());
    };
    Ok(projects)
}

#[derive(serde::Serialize)]
struct Entry<'a> {
    id: ProjectId,
    root: &'a str,
    name: &'a str,
    state: &'static str,
}

impl<'a> From<&'a Project> for Entry<'a> {
    fn from(p: &'a Project) -> Self {
        Self {
            id: p.id,
            root: &p.root,
            name: project::name(&p.root),
            state: project::state(p),
        }
    }
}

pub fn list(client: &mut Client) -> io::Result<()> {
    let projects = catalog(client)?;
    let entries = projects.iter().map(Entry::from);
    let mut out = io::stdout().lock();
    serde_json::Serializer::new(&mut out).collect_seq(entries)?;
    writeln!(out)
}

pub fn resolve(client: &mut Client, id: ProjectId) -> io::Result<Project> {
    // Do not gate a replay on the current state of the directory.
    catalog(client)?
        .into_iter()
        .find(|p| p.id == id)
        .ok_or_else(|| io::Error::other("Missing"))
}

pub fn open(client: &mut Client, id: &str, space: &str, options: &[String]) -> io::Result<()> {
    let (operation, mut options) = operation(options)?;
    let mut display = Display::default();
    while let [flag, value, rest @ ..] = options {
        display.option(flag, value)?;
        options = rest;
    }
    if !options.is_empty() {
        return Err(invalid());
    }
    let id: ProjectId = id.parse().map_err(io::Error::other)?;
    let space = space.parse().map_err(io::Error::other)?;
    let project = resolve(client, id)?;
    let launch = Launch {
        operation,
        instance: client.instance(),
        program: shell()?,
        args: Vec::new(),
        purpose: None,
        cwd: project.root.clone(),
        size: display.size()?,
        cell_pixels: display.cell_pixels,
    };
    let action = Action::OpenProject {
        launch,
        space,
        project,
    };
    eprintln!("operation {operation}");
    println!("{}", opened(client, action)?.pane);
    Ok(())
}
