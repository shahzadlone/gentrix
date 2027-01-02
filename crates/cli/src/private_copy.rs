//! Owner-only publication and reading of one file. Callers validate their own
//! document type and choose a fixed, non-executable file name and domain.
use super::*;
use gentrix_local::project;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    ffi::CString,
    fs::{self, File, OpenOptions},
    os::{
        fd::AsRawFd,
        unix::fs::{MetadataExt, OpenOptionsExt},
    },
    path::Path,
};

pub(super) fn run(
    args: &[String],
    name: &str,
    domain: &[u8],
    limit: u64,
    validate: fn(&[u8]) -> Result<(), Refusal>,
) -> io::Result<()> {
    let (folder, approval) = match args {
        [verb, folder] if verb == "review" => (folder, None),
        [verb, folder, approval] if verb == "save" => (folder, Some(approval.as_str())),
        _ => return Err(invalid()),
    };
    let mut body = Vec::new();
    io::stdin().take(limit + 1).read_to_end(&mut body)?;
    if body.len() as u64 > limit {
        return print_outcome(Outcome::Refused(Refusal::Exhausted));
    }
    match validate(&body).and_then(|()| publish(folder, approval, &body, name, domain)) {
        Ok(result) => {
            println!("{result}");
            Ok(())
        }
        Err(reason) => print_outcome(Outcome::Refused(reason)),
    }
}

pub(super) fn read(path: &str, limit: u64) -> Result<(Vec<u8>, fs::Metadata), Refusal> {
    read_file(Path::new(path), limit, 0o077)
}

// A profile managed outside Gentrix can be readable by other users. Only
// the explicit on-disk backup permits that; never relax private imports.
pub(super) fn read_profile(path: &Path, limit: u64) -> Result<(Vec<u8>, fs::Metadata), Refusal> {
    read_file(path, limit, 0o022)
}

fn read_file(path: &Path, limit: u64, forbidden: u32) -> Result<(Vec<u8>, fs::Metadata), Refusal> {
    // Pin the actual inode first. Even a nonblocking open of an arbitrary
    // device can have side effects; don't open it for I/O just to check.
    let pinned = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_PATH | libc::O_NOFOLLOW)
        .open(path)
        .map_err(|_| Refusal::Denied)?;
    read_pinned(&pinned, limit, forbidden)
}

pub(super) fn read_pinned(
    pinned: &File,
    limit: u64,
    forbidden: u32,
) -> Result<(Vec<u8>, fs::Metadata), Refusal> {
    let meta = pinned.metadata().map_err(|_| Refusal::StorageBlocked)?;
    // SAFETY: geteuid has no preconditions.
    if !meta.is_file()
        || meta.uid() != unsafe { libc::geteuid() }
        || meta.mode() & forbidden != 0
        || meta.nlink() != 1
    {
        return Err(Refusal::Denied);
    }
    if meta.len() > limit {
        return Err(Refusal::Exhausted);
    }
    let mut file = File::open(project::descriptor(pinned)).map_err(|_| Refusal::Denied)?;
    let mut body = Vec::with_capacity(meta.len() as usize);
    (&mut file)
        .take(limit + 1)
        .read_to_end(&mut body)
        .map_err(|_| Refusal::StorageBlocked)?;
    let after = file.metadata().map_err(|_| Refusal::StorageBlocked)?;
    if body.len() as u64 != meta.len()
        || after.len() != meta.len()
        || after.ctime() != meta.ctime()
        || after.ctime_nsec() != meta.ctime_nsec()
    {
        return Err(Refusal::Stale);
    }
    Ok((body, meta))
}

pub(super) fn publish(
    folder: &str,
    approval: Option<&str>,
    body: &[u8],
    name: &str,
    domain: &[u8],
) -> Result<Value, Refusal> {
    if folder.is_empty() {
        return Err(Refusal::Invalid);
    }
    let source = std::path::absolute(folder)
        .map_err(|_| Refusal::Invalid)?
        .into_os_string()
        .into_string()
        .map_err(|_| Refusal::Invalid)?;
    let (plan, identity) = project::review(source)?;
    let path = Path::new(&plan.root).join(name);
    let mut digest = Sha256::new();
    digest.update(domain);
    digest.update(plan.review.as_bytes());
    digest.update(body);
    let review = format!("{:x}", digest.finalize());
    if approval.is_some_and(|expected| expected != review) {
        return Err(Refusal::Stale);
    }
    let pinned = project::pin_directory(&plan.root, identity)?;
    let dir = File::open(project::descriptor(&pinned)).map_err(|_| Refusal::Denied)?;
    let directory = dir.metadata().map_err(|_| Refusal::Denied)?;
    // SAFETY: geteuid has no preconditions.
    if directory.uid() != unsafe { libc::geteuid() } || directory.mode() & 0o722 != 0o700 {
        return Err(Refusal::Denied);
    }
    let root = project::descriptor(&dir);
    match fs::symlink_metadata(Path::new(&root).join(name)) {
        Ok(_) => return Err(Refusal::Conflict),
        Err(e) if e.kind() == io::ErrorKind::NotFound => (),
        Err(_) => return Err(Refusal::Denied),
    }
    if approval.is_none() {
        return Ok(json!({"review":review, "path":path, "bytes":body.len()}));
    }
    // Stay unnamed through write and sync. A crash or short write cannot
    // leave a visible partial report. Never fall back to a public temp file.
    let mut file = OpenOptions::new()
        .write(true)
        .mode(0o600)
        .custom_flags(libc::O_TMPFILE)
        .open(&root)
        .map_err(|e| match e.raw_os_error() {
            Some(libc::EOPNOTSUPP | libc::EISDIR | libc::EINVAL) => Refusal::Unsupported,
            _ => Refusal::StorageBlocked,
        })?;
    let meta = file.metadata().map_err(|_| Refusal::StorageBlocked)?;
    if meta.mode() & 0o777 != 0o600 || meta.uid() != directory.uid() {
        return Err(Refusal::Denied);
    }
    file.write_all(body)
        .and_then(|()| file.sync_all())
        .map_err(|_| Refusal::StorageBlocked)?;
    let source = CString::new(project::descriptor(&file)).map_err(|_| Refusal::Invalid)?;
    let name = CString::new(name).map_err(|_| Refusal::Invalid)?;
    // SAFETY: both paths are terminated, both files stay open for the call.
    // Only the source descriptor is followed; linkat never replaces a name.
    if unsafe {
        libc::linkat(
            libc::AT_FDCWD,
            source.as_ptr(),
            dir.as_raw_fd(),
            name.as_ptr(),
            libc::AT_SYMLINK_FOLLOW,
        )
    } != 0
    {
        return Err(
            if io::Error::last_os_error().kind() == io::ErrorKind::AlreadyExists {
                Refusal::Conflict
            } else {
                Refusal::StorageBlocked
            },
        );
    }
    dir.sync_all().map_err(|_| Refusal::Unknown)?;
    Ok(json!({"saved":true, "path":path, "bytes":body.len()}))
}
