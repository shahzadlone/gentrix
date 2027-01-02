//! A removal review can inspect names, never open an entry. Resolve the job
//! through the exact tab cut, not through a path or a current process cwd.
use super::*;
use crate::folder_creation::absent;
use base64::{Engine, engine::general_purpose::STANDARD};
use gentrix_local::project::{self, files::version};
use std::os::unix::ffi::OsStrExt;
use std::{fs, path::Path};

const LIMIT: usize = 128;

fn member(
    client: &mut Client,
    tab: TabId,
    expected: Revision,
    target: Target,
) -> Result<TaskId, Refusal> {
    let layout = placement(client, target)?;
    if !layout.tabs.iter().any(|t| {
        t.id == tab && t.revision == expected && t.end.is_none() && t.targets().any(|p| p == target)
    }) {
        return Err(Refusal::Stale);
    }
    layout
        .tasks
        .iter()
        .find(|b| b.run == target.run)
        .map(|b| b.task)
        .ok_or(Refusal::Stale)
}

// A marker (even a broken link) prevents any claim about tracking. Do not
// follow it, start Git, or interpret configuration in a user's work tree.
fn marker(root: &str) -> Result<bool, Refusal> {
    for path in Path::new(root).ancestors() {
        match absent(&path.join(".git")) {
            Ok(()) => (),
            Err(Refusal::Conflict) => return Ok(true),
            Err(reason) => return Err(reason),
        }
    }
    Ok(false)
}

fn contents(folder: &ScratchFolder) -> Result<Value, Refusal> {
    let root = &folder.starting;
    let dir = project::pin_directory(root, folder.directory)?;
    let before = dir.metadata().map_err(|_| Refusal::Denied)?;
    let git = marker(root)?;
    let mut entries = Vec::new();
    let mut limited = false;
    for item in fs::read_dir(project::descriptor(&dir)).map_err(|_| Refusal::Denied)? {
        let item = item.map_err(|_| Refusal::Stale)?;
        let name = item.file_name();
        if name == ".git" {
            continue;
        }
        if entries.len() == LIMIT {
            limited = true;
            break;
        }
        let ty = item.file_type().map_err(|_| Refusal::Stale)?;
        let kind = if ty.is_file() {
            "file"
        } else if ty.is_dir() {
            "directory"
        } else if ty.is_symlink() {
            "link"
        } else {
            "special"
        };
        entries.push((name, kind));
    }
    let after = project::pin_directory(root, folder.directory)?
        .metadata()
        .map_err(|_| Refusal::Stale)?;
    if version(&before) != version(&after) || git != marker(root)? {
        return Err(Refusal::Stale);
    }
    entries.sort_unstable_by(|a, b| a.0.cmp(&b.0));
    let entries = entries
        .into_iter()
        .map(|(name, kind)| match name.to_str() {
            Some(text) => json!({"kind":kind,"name":text}),
            None => json!({"kind":kind,"bytes":STANDARD.encode(name.as_bytes())}),
        })
        .collect::<Vec<_>>();
    Ok(
        json!({"starting":root,"operation":folder.operation,"gitMarker":git,"limited":limited,"entries":entries}),
    )
}

pub(super) fn review(
    client: &mut Client,
    tab: TabId,
    expected: Revision,
    target: Target,
) -> Result<Value, Refusal> {
    if !client.supports("run.scratch") || !client.supports("tab.inspect") {
        return Err(Refusal::Unsupported);
    }
    let task = member(client, tab, expected, target)?;
    let folder = origin(client, task, target)?
        .as_deref()
        .map(contents)
        .transpose()?;
    if member(client, tab, expected, target)? != task {
        return Err(Refusal::Stale);
    }
    Ok(json!({"tab":tab,"revision":expected,"target":target,"task":task,"folder":folder}))
}
