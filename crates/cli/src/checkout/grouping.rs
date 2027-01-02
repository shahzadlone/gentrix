//! Opt-in discovery only. A marker is a boundary even when it is unreadable
//! or invalid. Never search past it for a more convenient repository.
use super::*;
use crate::{folder_creation::absent, project_file::Regular};
use gentrix_local::project::files::{beneath, display_control, hash, version};
use std::ffi::CStr;

#[derive(Serialize, PartialEq, Eq)]
pub(crate) struct Evidence {
    pub(crate) state: &'static str,
    pub(crate) checkout: Option<String>,
    pub(crate) relative: Option<String>,
    pub(crate) common: Option<String>,
    pub(crate) repository: Option<String>,
    // Serialized into the catalog pin, not the public row.
    pub(crate) witness: Option<String>,
}

impl Evidence {
    fn physical(state: &'static str) -> Self {
        Self {
            state,
            checkout: None,
            relative: None,
            common: None,
            repository: None,
            witness: None,
        }
    }
}

fn nearest(root: &Path) -> Result<Option<&Path>, Refusal> {
    for (depth, path) in root.ancestors().enumerate() {
        if depth > 64 {
            return Err(Refusal::Exhausted);
        }
        match absent(&path.join(".git")) {
            Ok(()) => (),
            Err(Refusal::Conflict) => return Ok(Some(path)),
            Err(reason) => return Err(reason),
        }
    }
    Ok(None)
}

fn metadata_file<'a>(dir: &File, name: &'a CStr, limit: u64) -> Result<Regular<'a>, Refusal> {
    let file = Regular::pin(dir, name)?;
    let meta = &file.before;
    // SAFETY: geteuid takes no arguments.
    if !(1..=limit).contains(&meta.len())
        || meta.uid() != unsafe { libc::geteuid() }
        || meta.mode() & 0o422 != 0o400
    {
        return Err(Refusal::Denied);
    }
    Ok(file)
}

// Check file types before layout reads pointers. In particular a gitfile
// must not turn an arbitrary directory into a source of registration data.
fn registration(checkout: &Project) -> Result<(Directory, Directory), Refusal> {
    let root = project::pin(checkout)?;
    let marker = beneath(&root, c".git")?
        .metadata()
        .map_err(|_| Refusal::Denied)?;
    if !marker.is_dir() {
        let file = metadata_file(&root, c".git", 4111)?;
        let admin = pointer(&Path::new(&checkout.root).join(".git"), "gitdir: ")?;
        file.verify(&root)?;
        let parent = admin.parent().ok_or(Refusal::Invalid)?;
        if !parent.ends_with("worktrees") {
            return Err(Refusal::Invalid);
        }
        directory(parent)?;
        let admin = directory(&admin)?;
        let pin = project::pin_directory(&admin.path, admin.identity)?;
        for name in [c"commondir", c"gitdir"] {
            metadata_file(&pin, name, 4111)?;
        }
    }
    let (admin, common) = layout(&checkout.root)?.ok_or(Refusal::Stale)?;
    if admin.path.chars().any(display_control) || common.path.chars().any(display_control) {
        return Err(Refusal::Denied);
    }
    let pin = project::pin_directory(&common.path, common.identity)?;
    if !matches!(beneath(&pin, c"commondir"), Err(Refusal::Missing)) {
        return Err(Refusal::Invalid);
    }
    // HEAD alone is not a repository. Check only the directory entries,
    // never enumerate refs, open objects or interpret configuration.
    for name in [c"objects", c"refs"] {
        let meta = beneath(&pin, name)?
            .metadata()
            .map_err(|_| Refusal::Denied)?;
        // SAFETY: geteuid takes no arguments.
        if !meta.is_dir()
            || meta.uid() != unsafe { libc::geteuid() }
            || meta.mode() & 0o122 != 0o100
        {
            return Err(Refusal::Denied);
        }
    }
    if admin != common {
        metadata_file(&pin, c"HEAD", 4096)?;
    }
    Ok((admin, common))
}

fn inspect(saved: &Project, path: &Path) -> Result<Evidence, Refusal> {
    let root = directory(path)?;
    // The ancestor lookup must still lead to the saved physical folder
    // before reading even a registration pointer.
    project::pin(saved)?;
    let checkout = Project {
        id: saved.id,
        root: root.path,
        identity: root.identity,
    };
    let pair = registration(&checkout)?;
    let (admin, common) = &pair;
    let pin = project::pin_directory(&admin.path, admin.identity)?;
    let head = metadata_file(&pin, c"HEAD", 4096)?;
    let name = match branch::read(&checkout)? {
        branch::Head::Branch(name) => Some(name),
        branch::Head::Detached => None,
        branch::Head::Plain => return Err(Refusal::Stale),
    };
    if registration(&checkout)? != pair {
        return Err(Refusal::Stale);
    }
    head.verify(&pin)?;
    let relative = Path::new(&saved.root)
        .strip_prefix(path)
        .map_err(|_| Refusal::Stale)?
        .to_str()
        .ok_or(Refusal::Unsupported)?;
    let witness = hash((
        "gentrix.checkout.witness.v1",
        checkout.identity,
        admin,
        common.identity,
        name,
        version(&head.before),
    ))?;
    Ok(Evidence {
        state: "checkout",
        checkout: Some(checkout.root),
        relative: Some(relative.to_owned()),
        common: Some(pair.1.path),
        repository: Some(hash(("gentrix.repository.v1", pair.1.identity))?),
        witness: Some(witness),
    })
}

fn discover(saved: &Project) -> Result<Evidence, Refusal> {
    let root = Path::new(&saved.root);
    if saved.root.chars().any(display_control) || root.components().any(|p| p.as_os_str() == ".git")
    {
        return Err(Refusal::Denied);
    }
    let found = nearest(root)?;
    let evidence = match found {
        Some(path) => inspect(saved, path)?,
        None => Evidence::physical("plain"),
    };
    if nearest(root)? != found {
        return Err(Refusal::Stale);
    }
    project::pin(saved)?;
    Ok(evidence)
}

pub(crate) fn observe(saved: &Project) -> Evidence {
    match project::state(saved) {
        "available" => discover(saved).unwrap_or_else(|_| Evidence::physical("unavailable")),
        state => Evidence::physical(state),
    }
}
