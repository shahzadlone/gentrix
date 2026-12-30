//! A kept read is evidence, never a live buffer. First identify the current
//! entry without reading contents. A separate request approves those bytes.
use super::*;
use crate::{
    checkout::staged::{Spacing, compare::unified},
    project_file::{Content, text_request},
};
use gentrix_local::project::files::{MAX_TEXT, created};
use std::fs::Metadata;

#[derive(Serialize)]
pub(super) struct Preview {
    #[serde(flatten)]
    content: Content,
    identity: Option<String>,
    digest: Option<String>,
}

fn identity(project: &Project, meta: &Metadata) -> Result<String, Refusal> {
    hash((
        "file-identity",
        project.id,
        meta.dev(),
        meta.ino(),
        created(meta)?,
    ))
}

fn binding(project: &Project, key: &Key, identity: &str, text: &str) -> Result<String, Refusal> {
    hash(("kept-text", project.id, key, identity, text))
}

pub(super) fn read(project: &Project, file: &Regular<'_>, key: &Key) -> Result<Preview, Refusal> {
    let content = file.content()?;
    // A filesystem without file birth timestamps still supports ordinary
    // private previews. Never infer physical continuity from inode alone.
    let identity = match identity(project, &file.before) {
        Ok(value) => Some(value),
        Err(Refusal::Unsupported) => None,
        Err(reason) => return Err(reason),
    };
    let digest = match (&identity, &content.text) {
        (Some(pin), Some(text)) => Some(binding(project, key, pin, text)?),
        _ => None,
    };
    Ok(Preview {
        content,
        identity,
        digest,
    })
}

#[derive(Serialize)]
struct Current {
    project: ProjectId,
    selection: Key,
    identity: String,
    current: Key,
    size: Revision,
}

fn metadata(project: &Project) -> Result<Current, Refusal> {
    let selection: Key = request()?;
    let path = decode(&selection)?;
    let file = Regular::pin(&project::pin(project)?, &path)?;
    let current = Key {
        version: stamp(project, &selection.path, &file.before)?,
        path: selection.path.clone(),
    };
    let identity = identity(project, &file.before)?;
    file.verify(&project::pin(project).map_err(|_| Refusal::Stale)?)?;
    Ok(Current {
        project: project.id,
        selection,
        identity,
        current,
        size: Revision(file.before.len()),
    })
}

pub(crate) fn current(client: &mut Client, id: &str) -> io::Result<()> {
    let project = projects::resolve(client, id.parse().map_err(io::Error::other)?)?;
    publish(client, &project, metadata(&project))
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Selection {
    kept: Key,
    original: String,
    digest: String,
    current: Key,
    identity: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Input {
    selection: Selection,
    content: String,
}

#[derive(Serialize)]
struct Comparison<'a> {
    project: ProjectId,
    selection: &'a Selection,
    before: &'a str,
    after: &'a str,
    spacing: Spacing,
    kind: &'static str,
    patch: Option<String>,
}

fn diff<'a>(
    project: &Project,
    input: &'a Input,
    spacing: Spacing,
) -> Result<Comparison<'a>, Refusal> {
    let selection = &input.selection;
    if input.content.len() > MAX_TEXT {
        return Err(Refusal::Exhausted);
    }
    if input.content.contains('\0') || selection.kept.path != selection.current.path {
        return Err(Refusal::Invalid);
    }
    let path = decode(&selection.current)?;
    if binding(
        project,
        &selection.kept,
        &selection.original,
        &input.content,
    )? != selection.digest
    {
        return Err(Refusal::Stale);
    }
    let file = Regular::pin(&project::pin(project)?, &path).map_err(|_| Refusal::Stale)?;
    if stamp(project, &selection.current.path, &file.before)? != selection.current.version
        || identity(project, &file.before)? != selection.identity
    {
        return Err(Refusal::Stale);
    }
    let content = file.content()?;
    let (kind, patch) = if let Some(text) = content.text {
        unified(
            Instant::now() + Duration::from_secs(5),
            &input.content,
            &text,
            spacing,
        )?
    } else {
        (content.kind, None)
    };
    file.verify(&project::pin(project).map_err(|_| Refusal::Stale)?)?;
    Ok(Comparison {
        project: project.id,
        selection,
        before: &selection.kept.version,
        after: &selection.current.version,
        spacing,
        kind,
        patch,
    })
}

pub(crate) fn compare(client: &mut Client, id: &str, spacing: Spacing) -> io::Result<()> {
    let project = projects::resolve(client, id.parse().map_err(io::Error::other)?)?;
    let input = match text_request::<Input>() {
        Ok(input) => input,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    publish(client, &project, diff(&project, &input, spacing))
}
