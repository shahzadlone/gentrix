//! A local HEAD hint only. Do not resolve the ref, parse config, load objects
//! or ask Git which branch the user should work on.
use super::*;
use crate::project_file::Regular;
use gentrix_local::project::files::{beneath, display_control, version};

// Project discovery includes inactive projects, unlike task-scoped search.
// Keep an observation for every ID; a budget cutoff isn't a plain folder.
pub(crate) fn catalog(client: &mut Client) -> io::Result<()> {
    #[derive(Serialize)]
    struct Row<'a> {
        project: ProjectId,
        root: &'a str,
        state: &'static str,
        branch: Option<String>,
    }
    #[derive(Serialize)]
    struct Report<'a> {
        instance: Instance,
        projects: Vec<Row<'a>>,
    }
    if !client.supports("project.inspect") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let saved = projects::catalog(client)?;
    let deadline = Instant::now() + Duration::from_secs(3);
    let projects = saved
        .iter()
        .map(|project| {
            let (state, branch) = if Instant::now() >= deadline {
                ("unchecked", None)
            } else {
                match read(project) {
                    Ok(Head::Branch(name)) => ("named", Some(name)),
                    Ok(Head::Detached) => ("detached", None),
                    Ok(Head::Plain) => ("plain", None),
                    Err(_) => ("unavailable", None),
                }
            };
            Row {
                project: project.id,
                root: &project.root,
                state,
                branch,
            }
        })
        .collect();
    if projects::catalog(client)? != saved {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    print_private(&Report {
        instance: client.instance(),
        projects,
    })
}

pub(crate) enum Head {
    Plain,
    Detached,
    Branch(String),
}

fn parse(text: &str) -> Result<Head, Refusal> {
    let line = text
        .strip_suffix("\r\n")
        .or_else(|| text.strip_suffix('\n'))
        .unwrap_or(text);
    if matches!(line.len(), 40 | 64) && line.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Ok(Head::Detached);
    }
    let name = line
        .strip_prefix("ref: refs/heads/")
        .ok_or(Refusal::Invalid)?;
    validate(name)?;
    Ok(Head::Branch(name.to_owned()))
}

pub(super) fn validate(name: &str) -> Result<(), Refusal> {
    if name.ends_with('.')
        || name.contains("..")
        || name.contains("@{")
        || name.contains([' ', '~', '^', ':', '?', '*', '[', '\\'])
        || name.chars().any(display_control)
        || name
            .split('/')
            .any(|s| s.is_empty() || s.starts_with('.') || s.ends_with(".lock"))
    {
        return Err(Refusal::Invalid);
    }
    Ok(())
}

pub(crate) fn read(saved: &Project) -> Result<Head, Refusal> {
    let root = project::pin(saved)?;
    let marker = match beneath(&root, c".git") {
        Ok(file) => file.metadata().map_err(|_| Refusal::Denied)?,
        Err(Refusal::Missing) => return Ok(Head::Plain),
        Err(reason) => return Err(reason),
    };
    if !(marker.is_dir() || marker.is_file() && marker.nlink() == 1) {
        return Err(Refusal::Denied);
    }
    let registration = layout(&saved.root)?.ok_or(Refusal::Stale)?;
    let admin = &registration.0;
    let directory = project::pin_directory(&admin.path, admin.identity)?;
    let head = Regular::pin(&directory, c"HEAD")?;
    if head.before.len() > 4096 || head.before.mode() & 0o022 != 0 {
        return Err(Refusal::Denied);
    }
    let mut text = String::new();
    head.open()?
        .take(4097)
        .read_to_string(&mut text)
        .map_err(|_| Refusal::Invalid)?;
    if text.len() as u64 != head.before.len()
        || layout(&saved.root)?.as_ref() != Some(&registration)
    {
        return Err(Refusal::Stale);
    }
    head.verify(&directory)?;
    let after = beneath(&project::pin(saved)?, c".git")?
        .metadata()
        .map_err(|_| Refusal::Stale)?;
    if version(&after) != version(&marker) {
        return Err(Refusal::Stale);
    }
    parse(&text)
}
