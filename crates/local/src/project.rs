//! Resolve without entering the directory, enumerating its contents or invoking
//! project tools. A launch uses the pinned descriptor, never a second path lookup.
pub mod executable;
pub mod files;
use super::*;
use std::time::UNIX_EPOCH;

pub fn name(root: &str) -> &str {
    root.rsplit_once('/')
        .map_or(root, |(_, name)| if name.is_empty() { "/" } else { name })
}

fn valid(path: &str) -> bool {
    path.starts_with('/')
        && path.len() < 4096
        && !path.chars().any(|c| {
            c.is_control() || matches!(c, '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
        })
}

pub fn valid_record(project: &Project) -> bool {
    valid_directory(&project.root, project.identity)
}

pub(super) fn valid_directory(root: &str, identity: DirectoryIdentity) -> bool {
    valid(root)
        && (root == "/" || root[1..].split('/').all(|s| !matches!(s, "" | "." | "..")))
        && identity.created_nanos < 1_000_000_000
}

fn refusal(error: io::Error) -> Refusal {
    match error.kind() {
        io::ErrorKind::NotFound => Refusal::Missing,
        io::ErrorKind::NotADirectory | io::ErrorKind::InvalidInput => Refusal::Invalid,
        io::ErrorKind::PermissionDenied => Refusal::Denied,
        io::ErrorKind::Unsupported => Refusal::Unsupported,
        _ => Refusal::Offline,
    }
}

fn directory(path: &str) -> Result<File, Refusal> {
    if !valid(path) {
        return Err(Refusal::Invalid);
    }
    OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_PATH | libc::O_DIRECTORY)
        .open(path)
        .map_err(refusal)
}

fn identity(file: &File) -> Result<DirectoryIdentity, Refusal> {
    let meta = file.metadata().map_err(refusal)?;
    if !meta.is_dir() {
        return Err(Refusal::Invalid);
    }
    let birth = meta
        .created()
        .map_err(refusal)?
        .duration_since(UNIX_EPOCH)
        .map_err(|_| Refusal::Unsupported)?;
    Ok(DirectoryIdentity {
        device: Revision(meta.dev()),
        inode: Revision(meta.ino()),
        created_secs: Revision(birth.as_secs()),
        created_nanos: birth.subsec_nanos(),
    })
}

pub fn descriptor(file: &File) -> String {
    format!("/proc/self/fd/{}", file.as_raw_fd())
}

fn resolved(file: &File) -> Result<String, Refusal> {
    let path = fs::read_link(descriptor(file)).map_err(refusal)?;
    let root = path
        .into_os_string()
        .into_string()
        .map_err(|_| Refusal::Invalid)?;
    if !valid(&root) || root.ends_with(" (deleted)") {
        return Err(Refusal::Invalid);
    }
    Ok(root)
}

pub fn review(source: String) -> Result<(ProjectReview, DirectoryIdentity), Refusal> {
    let file = directory(&source)?;
    review_directory(source, &file)
}

// Discovery already holds a descriptor opened beneath the selected parent.
// Do not resolve the child a second time through a possibly substituted link.
pub fn review_directory(
    source: String,
    file: &File,
) -> Result<(ProjectReview, DirectoryIdentity), Refusal> {
    let identity = identity(file)?;
    let root = resolved(file)?;
    let mut hash = Sha256::new();
    hash.update(b"gentrix.v1.project.review\0");
    hash.update(serde_json::to_vec(&(&source, &root, identity)).unwrap());
    let review = format!("{:x}", hash.finalize());
    Ok((
        ProjectReview {
            source,
            name: name(&root).into(),
            root,
            review,
            existing: None,
        },
        identity,
    ))
}

pub fn pin(project: &Project) -> Result<File, Refusal> {
    pin_directory(&project.root, project.identity)
}

pub fn pin_directory(root: &str, expected: DirectoryIdentity) -> Result<File, Refusal> {
    let file = directory(root)?;
    if identity(&file)? != expected || resolved(&file)? != root {
        return Err(Refusal::Stale);
    }
    Ok(file)
}

pub fn state(project: &Project) -> &'static str {
    match pin(project) {
        Ok(_) => "available",
        Err(Refusal::Missing) => "missing",
        Err(Refusal::Stale | Refusal::Invalid) => "changed",
        Err(_) => "unavailable",
    }
}

pub fn relocation_binding(request: &ProjectRelocation) -> [u8; 32] {
    let mut hash = Sha256::new();
    hash.update(b"gentrix.v1.project.relocate\0");
    serde_json::to_writer(&mut hash, request).unwrap();
    hash.finalize().into()
}

pub fn valid_relocation(request: &ProjectRelocation) -> bool {
    request.operation != request.previous
        && request.root != request.project.root
        && valid_record(&request.project)
        && valid_directory(&request.root, request.project.identity)
}

pub fn fingerprint(project: &Project) -> [u8; 32] {
    Sha256::digest(serde_json::to_vec(project).unwrap()).into()
}
