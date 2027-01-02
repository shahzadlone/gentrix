//! User-selected program tab, never a remembered shell or a restart recipe.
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
    cwd: String,
    #[serde(
        default,
        deserialize_with = "version",
        skip_serializing_if = "Option::is_none"
    )]
    expected_version: Option<String>,
}

fn version<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Option<String>, D::Error> {
    String::deserialize(input).map(Some)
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
    client: &Client,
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
    if !programs::valid_args(&source.args)
        || !source.cwd.starts_with('/')
        || source.cwd.chars().any(display_control)
    {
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
    let (folder, directory) = project::review(source.cwd.clone())?;
    if folder.root.chars().any(display_control) {
        return Err(Refusal::Invalid);
    }
    let review = hash((
        "gentrix.program.tab.v1",
        operation,
        layout.instance,
        space,
        layout.revision,
        &source,
        &program.version,
        &folder.root,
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
        cwd: folder.root,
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
    client: &Client,
    layout: &Layout,
    space: SpaceId,
    operation: OperationId,
    token: &str,
) -> Result<Action, Refusal> {
    let plan = prepare(client, layout, space, operation)?;
    if token != plan.review {
        return Err(Refusal::Stale);
    }
    Ok(Action::ProgramTab {
        launch: Launch {
            operation,
            instance: plan.instance,
            program: plan.source.program,
            args: plan.source.args,
            cwd: plan.cwd,
            size: Size::DEFAULT,
            purpose: None,
            cell_pixels: None,
        },
        layout: plan.layout,
        space,
        directory: plan.directory,
        executable: plan.version,
    })
}
