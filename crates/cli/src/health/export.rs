//! Offline export. Never sample a new desk in place of the reviewed report.
use super::*;
use gentrix_local::project;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    ffi::CString,
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    os::{
        fd::AsRawFd,
        unix::fs::{MetadataExt, OpenOptionsExt},
    },
    path::Path,
};

const LIMIT: u64 = 16 * 1024;
const NAME: &str = "gentrix-diagnostics.json";

pub(crate) fn run(args: &[String]) -> io::Result<()> {
    let (folder, approval) = match args {
        [verb, folder] if verb == "review" => (folder, None),
        [verb, folder, approval] if verb == "save" => (folder, Some(approval.as_str())),
        _ => return Err(invalid()),
    };
    let mut body = Vec::new();
    io::stdin().take(LIMIT + 1).read_to_end(&mut body)?;
    match export(folder, approval, &body) {
        Ok(result) => {
            println!("{result}");
            Ok(())
        }
        Err(reason) => print_outcome(Outcome::Refused(reason)),
    }
}

fn validate(body: &[u8]) -> Result<(), Refusal> {
    if body.len() as u64 > LIMIT {
        return Err(Refusal::Exhausted);
    }
    // Reject duplicate, missing and unknown fields (including nested ones),
    // alternate array encodings of records and arbitrary version strings.
    // Preserve the actual reviewed order and whitespace, including a final LF.
    let d: Diagnostics<'_> = serde_json::from_slice(body).map_err(|_| Refusal::Invalid)?;
    if d.schema != 1
        || d.protocol != VERSION
        || d.client_version != env!("CARGO_PKG_VERSION")
        || serde_json::from_slice::<Value>(body).map_err(|_| Refusal::Invalid)? != json!(d)
    {
        return Err(Refusal::Invalid);
    }
    Ok(())
}

fn export(folder: &str, approval: Option<&str>, body: &[u8]) -> Result<Value, Refusal> {
    validate(body)?;
    if folder.is_empty() {
        return Err(Refusal::Invalid);
    }
    let source = std::path::absolute(folder)
        .map_err(|_| Refusal::Invalid)?
        .into_os_string()
        .into_string()
        .map_err(|_| Refusal::Invalid)?;
    let (plan, identity) = project::review(source)?;
    let path = Path::new(&plan.root).join(NAME);
    let mut digest = Sha256::new();
    digest.update(b"gentrix.v1.diagnostics.export\0");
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
    match fs::symlink_metadata(Path::new(&root).join(NAME)) {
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
    let name = CString::new(NAME).map_err(|_| Refusal::Invalid)?;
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
