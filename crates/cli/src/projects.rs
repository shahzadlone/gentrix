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

pub(super) fn repair(client: &mut Client, args: &[String]) -> io::Result<()> {
    use sha2::{Digest, Sha256};
    if !client.supports("project.relocate") {
        return Err(io::Error::other("Unsupported"));
    }
    let token = |change: &ProjectRelocation| {
        format!("{:x}", Sha256::digest(project::relocation_binding(change)))
    };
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
            print_private(&serde_json::json!({"request":change, "review":token(&change)}))
        }
        [verb, review] if verb == "apply" => {
            let change: Box<ProjectRelocation> = project_file::text_request()
                .map_err(|reason| io::Error::other(format!("{reason:?}")))?;
            if change.instance != instance
                || !project::valid_relocation(&change)
                || token(&change) != *review
            {
                return Err(io::Error::other("Stale"));
            }
            let operation = change.operation;
            eprintln!(
                "operation {operation} · If unknown, inspect this ID before taking any further action."
            );
            let Outcome::ProjectRelocated(receipt) =
                tabs::checked(client, Action::RelocateProject(change))?
            else {
                return Err(io::Error::other("Unknown"));
            };
            if receipt.operation != operation || token(&receipt) != *review {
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
