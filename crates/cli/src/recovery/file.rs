//! One explicitly named file, never a directory scan or an invocation of a
//! repository tool. The path, file and reference digest stay on this client.
use super::*;
use gentrix_local::project;
use serde::{Deserialize, Serialize};
use std::{
    ffi::{CStr, CString},
    fs::{File, Metadata, OpenOptions},
    os::{
        fd::{AsRawFd, FromRawFd},
        unix::fs::{MetadataExt, OpenOptionsExt},
    },
    time::UNIX_EPOCH,
};

const MAX_REQUEST: u64 = 32 << 10;
const MAX_FILE: u64 = 16 << 20;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Input {
    path: String,
    sha256: Option<String>,
}

pub(super) struct Check {
    path: CString,
    expected: Option<String>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct Observation {
    bytes: Revision,
    modified_unix_ms: Option<Revision>,
    sha256: String,
    matches: Option<bool>,
}

pub(super) fn request() -> Result<Check, Refusal> {
    let mut body = Vec::new();
    io::stdin()
        .take(MAX_REQUEST + 1)
        .read_to_end(&mut body)
        .map_err(|_| Refusal::Invalid)?;
    if body.len() as u64 > MAX_REQUEST {
        return Err(Refusal::Exhausted);
    }
    if body.trim_ascii_start().first() != Some(&b'{') {
        return Err(Refusal::Invalid);
    }
    let Input { path, sha256 } = serde_json::from_slice(&body).map_err(|_| Refusal::Invalid)?;
    if path.len() >= 4096
        || path.split('/').any(|s| matches!(s, "" | "." | ".."))
        || path.chars().any(|c| {
            c.is_control() || matches!(c, '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
        })
        || sha256
            .as_ref()
            .is_some_and(|s| s.len() != 64 || !s.bytes().all(|v| v.is_ascii_hexdigit()))
    {
        return Err(Refusal::Invalid);
    }
    Ok(Check {
        path: CString::new(path).map_err(|_| Refusal::Invalid)?,
        expected: sha256,
    })
}

fn beneath(root: &File, path: &CStr) -> Result<File, Refusal> {
    // SAFETY: open_how consists of integer fields. Unused fields must be zero.
    let mut how: libc::open_how = unsafe { std::mem::zeroed() };
    how.flags = (libc::O_PATH | libc::O_CLOEXEC) as u64;
    how.resolve = libc::RESOLVE_BENEATH | libc::RESOLVE_NO_SYMLINKS | libc::RESOLVE_NO_XDEV;
    // SAFETY: the root descriptor and NUL-terminated path are live for the
    // call. Kernel path resolution checks every component in one operation.
    let fd = unsafe {
        libc::syscall(
            libc::SYS_openat2,
            root.as_raw_fd(),
            path.as_ptr(),
            &how,
            size_of_val(&how),
        )
    };
    if fd < 0 {
        return Err(match io::Error::last_os_error().raw_os_error() {
            Some(libc::ENOENT) => Refusal::Missing,
            Some(libc::ENOSYS | libc::EINVAL) => Refusal::Unsupported,
            Some(libc::EAGAIN) => Refusal::Stale,
            _ => Refusal::Denied,
        });
    }
    // SAFETY: successful openat2 transferred a new descriptor to this call.
    Ok(unsafe { File::from_raw_fd(fd as i32) })
}

fn unchanged(old: &Metadata, new: &Metadata) -> bool {
    old.dev() == new.dev()
        && old.ino() == new.ino()
        && old.len() == new.len()
        && old.mtime() == new.mtime()
        && old.mtime_nsec() == new.mtime_nsec()
        && old.ctime() == new.ctime()
        && old.ctime_nsec() == new.ctime_nsec()
        && new.nlink() == 1
}

impl Check {
    pub(super) fn observe(&self, project: &Project) -> Result<Observation, Refusal> {
        let root = project::pin(project).map_err(|_| Refusal::Stale)?;
        // Check type *before* opening for content. A FIFO or a device must
        // never block the check or be activated by a read.
        let handle = beneath(&root, &self.path)?;
        let before = handle.metadata().map_err(|_| Refusal::Denied)?;
        if !before.is_file() || before.nlink() != 1 {
            return Err(Refusal::Denied);
        }
        if before.len() > MAX_FILE {
            return Err(Refusal::Exhausted);
        }
        let file = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOATIME | libc::O_NONBLOCK)
            .open(project::descriptor(&handle))
            .map_err(|_| Refusal::Denied)?;
        let mut digest = Sha256::new();
        let mut data = file.take(before.len() + 1);
        let mut buf = [0; 32 << 10];
        loop {
            let n = data.read(&mut buf).map_err(|_| Refusal::Offline)?;
            if n == 0 {
                break;
            }
            digest.update(&buf[..n]);
        }
        if data.limit() != 1 {
            return Err(Refusal::Stale);
        }
        // A rename can leave the original descriptor readable. Recheck both
        // names before reporting the digest, not just the held inode.
        let current = project::pin(project).map_err(|_| Refusal::Stale)?;
        let after = beneath(&current, &self.path)
            .map_err(|_| Refusal::Stale)?
            .metadata()
            .map_err(|_| Refusal::Stale)?;
        if !unchanged(&before, &after) {
            return Err(Refusal::Stale);
        }
        let sha256 = format!("{:x}", digest.finalize());
        Ok(Observation {
            bytes: Revision(before.len()),
            modified_unix_ms: before
                .modified()
                .ok()
                .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
                .and_then(|d| u64::try_from(d.as_millis()).ok())
                .map(Revision),
            matches: self
                .expected
                .as_ref()
                .map(|expected| expected.eq_ignore_ascii_case(&sha256)),
            sha256,
        })
    }
}
