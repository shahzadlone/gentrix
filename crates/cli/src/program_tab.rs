//! User-selected terminal programs, never remembered shells or restart recipes.
use super::*;
use gentrix_local::project::{
    self, executable,
    files::{display_control, hash},
};
use serde::{Deserialize, Serialize};

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Source {
    program: String,
    args: Vec<String>,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    cwd: Option<String>,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    expected_version: Option<String>,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    placement: Option<Placement>,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    project: Option<ProjectId>,
}

// An explicit null placement must not turn a malformed split into a tab.
fn present<'de, T: Deserialize<'de>, D: serde::Deserializer<'de>>(
    input: D,
) -> Result<Option<T>, D::Error> {
    T::deserialize(input).map(Some)
}

fn destination(
    client: &mut Client,
    layout: &Layout,
    space: SpaceId,
    source: &Source,
) -> Result<(String, DirectoryIdentity), Refusal> {
    if let Some(at) = source.placement {
        if !client.supports("program.split") || !client.supports("pane.split") {
            return Err(Refusal::Unsupported);
        }
        let tab = layout
            .tabs
            .iter()
            .find(|tab| tab.id == at.tab)
            .ok_or(Refusal::Stale)?;
        gentrix_core::layout::check_split(tab, at)?;
        if tab.space.unwrap_or(layout.space) != space
            || at.anchor.instance != layout.instance
            || !layout
                .tasks
                .iter()
                .any(|b| b.run == at.anchor.run && b.project == source.project)
        {
            return Err(Refusal::Stale);
        }
        if let Some(id) = source.project {
            if source.cwd.is_some() {
                return Err(Refusal::Invalid);
            }
            if !client.supports("project.open") {
                return Err(Refusal::Unsupported);
            }
            let binding = projects::resolve(client, id).map_err(|_| Refusal::Stale)?;
            project::pin(&binding)?;
            return Ok((binding.root, binding.identity));
        }
    } else if source.project.is_some() {
        return Err(Refusal::Invalid);
    }
    let cwd = source.cwd.as_ref().ok_or(Refusal::Invalid)?;
    if !cwd.starts_with('/') || cwd.chars().any(display_control) {
        return Err(Refusal::Invalid);
    }
    let (folder, directory) = project::review(cwd.clone())?;
    Ok((folder.root, directory))
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Review<'a> {
    operation: OperationId,
    instance: Instance,
    space: SpaceId,
    space_name: &'a str,
    layout: Revision,
    source: Source,
    executable: String,
    format: &'static str,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    interpreters: Vec<executable::Interpreter>,
    cwd: String,
    review: String,
    #[serde(skip)]
    directory: DirectoryIdentity,
    #[serde(skip)]
    version: String,
}

fn prepare<'a>(
    client: &mut Client,
    layout: &'a Layout,
    space: SpaceId,
    operation: OperationId,
) -> Result<Review<'a>, Refusal> {
    if !["program.tab", "space.open", "shell.directory"]
        .iter()
        .all(|s| client.supports(s))
    {
        return Err(Refusal::Unsupported);
    }
    let space_name = spaces::names(layout)
        .find(|(id, _)| *id == space)
        .ok_or(Refusal::Stale)?
        .1;
    let source: Source = programs::source()?;
    if !programs::valid_args(&source.args) {
        return Err(Refusal::Invalid);
    }
    let program = executable::pin(&source.program)?;
    if !program.interpreters.is_empty() && !client.supports("program.script") {
        return Err(Refusal::Unsupported);
    }
    if source
        .expected_version
        .as_ref()
        .is_some_and(|v| v != &program.version)
    {
        return Err(Refusal::Stale);
    }
    let (cwd, directory) = destination(client, layout, space, &source)?;
    if cwd.chars().any(display_control) {
        return Err(Refusal::Invalid);
    }
    let review = hash((
        if source.placement.is_some() {
            "gentrix.program.split.v1"
        } else {
            "gentrix.program.tab.v1"
        },
        operation,
        layout.instance,
        space,
        layout.revision,
        &source,
        &program.version,
        &cwd,
        directory,
    ))?;
    Ok(Review {
        operation,
        instance: layout.instance,
        space,
        space_name,
        layout: layout.revision,
        source,
        executable: program.path,
        format: program.format,
        interpreters: program.interpreters,
        cwd,
        directory,
        version: program.version,
        review,
    })
}

pub(super) fn review(client: &mut Client, id: &str, expected: &str) -> io::Result<()> {
    let space = id.parse().map_err(io::Error::other)?;
    let revision = revision(expected)?;
    if !client.supports("program.tab") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    if tabs::storage(client)?.is_some() {
        return print_outcome(Outcome::Refused(Refusal::StorageBlocked));
    }
    let (layout, _) = tabs::tabs(client)?;
    if layout.instance != client.instance() || layout.revision != revision {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    match prepare(client, &layout, space, Client::operation_id()?) {
        Ok(plan) => print_private(&plan),
        Err(reason) => print_outcome(Outcome::Refused(reason)),
    }
}

pub(super) fn confirm(
    client: &mut Client,
    layout: &Layout,
    space: SpaceId,
    operation: OperationId,
    token: &str,
) -> Result<Action, Refusal> {
    let plan = prepare(client, layout, space, operation)?;
    if token != plan.review {
        return Err(Refusal::Stale);
    }
    let launch = Launch {
        operation,
        instance: plan.instance,
        program: plan.source.program,
        args: plan.source.args,
        cwd: plan.cwd,
        size: Size::DEFAULT,
        purpose: None,
        cell_pixels: None,
    };
    if let Some(placement) = plan.source.placement {
        let project = plan.source.project.map(|id| Project {
            id,
            root: launch.cwd.clone(),
            identity: plan.directory,
        });
        return Ok(Action::ProgramSplit(Box::new(ProgramSplit {
            launch,
            layout: plan.layout,
            space,
            directory: plan.directory,
            executable: plan.version,
            placement,
            project,
        })));
    }
    Ok(Action::ProgramTab {
        launch,
        layout: plan.layout,
        space,
        directory: plan.directory,
        executable: plan.version,
    })
}
