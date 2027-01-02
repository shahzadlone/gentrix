//! Scratch evidence comes from an exact launch, not a directory name.
mod promotion;
mod retained;
use super::*;
use folder_creation::{Purpose, output};
use serde_json::{Value, json};

pub(super) fn identity(operation: OperationId, root: &str) -> io::Result<DirectoryIdentity> {
    Purpose::Scratch
        .verify(operation, root)
        .and_then(|(status, directory)| {
            if status == "published" {
                Ok(directory)
            } else {
                Err(Refusal::Unknown)
            }
        })
        .map_err(|reason| {
            io::Error::other(format!(
                "Scratch folder unavailable ({reason:?}). Nothing started."
            ))
        })
}

fn observe(client: &mut Client, action: Action) -> Result<Outcome, Refusal> {
    match client.request(action).map_err(|_| Refusal::Offline)? {
        Outcome::Refused(reason) => Err(reason),
        outcome => Ok(outcome),
    }
}

fn placement(client: &mut Client, target: Target) -> Result<Layout, Refusal> {
    if target.instance != client.instance() {
        return Err(Refusal::Stale);
    }
    let Outcome::Tabs { layout, .. } = observe(client, Action::Tabs {})? else {
        return Err(Refusal::Invalid);
    };
    gentrix_core::layout::validate(&layout)?;
    if layout.instance != target.instance {
        return Err(Refusal::Stale);
    }
    Ok(layout)
}

pub(super) fn origin(
    client: &mut Client,
    task: TaskId,
    target: Target,
) -> Result<Option<Box<ScratchFolder>>, Refusal> {
    if target.instance != client.instance() {
        return Err(Refusal::Stale);
    }
    if !client.supports("run.scratch") {
        return Err(Refusal::Unsupported);
    }
    match observe(client, Action::ScratchFolder { task, target })? {
        Outcome::ScratchFolder {
            task: found,
            target: original,
            folder,
        } if task == found && target == original => Ok(folder),
        _ => Err(Refusal::Invalid),
    }
}

pub(super) fn inspect(client: &mut Client, task: TaskId, target: Target) -> io::Result<()> {
    output(
        origin(client, task, target)
            .map(|folder| json!({"task":task,"target":target,"folder":folder})),
    )
}

pub(super) fn run(client: &mut Client, args: &[String]) -> io::Result<()> {
    match args {
        [cmd, tab, rev, flag, exact] if cmd == "retained" && flag == "--target" => output((|| {
            retained::review(
                client,
                tab.parse().map_err(|_| Refusal::Invalid)?,
                revision(rev).map_err(|_| Refusal::Invalid)?,
                serde_json::from_str(exact).map_err(|_| Refusal::Invalid)?,
            )
        })(
        )),
        [cmd, ..] if matches!(cmd.as_str(), "promote-review" | "promote") => {
            if !client.supports("project.inspect") {
                return output(Err(Refusal::Unsupported));
            }
            output(promotion::execute(client, args))
        }
        _ => Purpose::Scratch.run(client, args),
    }
}
