//! No working path goes to a diff driver. Both byte streams have already
//! passed the private preview limits; neither is stored in a Git object.
use super::*;
use std::{
    io::Seek,
    os::{
        fd::{AsRawFd, FromRawFd},
        unix::process::CommandExt,
    },
};

fn memory(text: &str) -> Result<File, Refusal> {
    // SAFETY: memfd_create copies the NUL-terminated name and returns a new
    // owned file descriptor on success. There is no filesystem pathname.
    let fd = unsafe { libc::memfd_create(c"gentrix-diff".as_ptr(), libc::MFD_CLOEXEC) };
    if fd < 0 {
        return Err(Refusal::Unsupported);
    }
    let mut file = unsafe { File::from_raw_fd(fd) };
    file.write_all(text.as_bytes())
        .and_then(|_| file.rewind())
        .map_err(|_| Refusal::Offline)?;
    Ok(file)
}

pub(crate) fn unified(
    deadline: Instant,
    before: &str,
    after: &str,
    spacing: Spacing,
) -> Result<(&'static str, Option<String>), Refusal> {
    if before == after {
        return Ok(("same_text", None));
    }
    let working = memory(after)?;
    let fd = working.as_raw_fd();
    let mut command = Command::new("/usr/bin/diff");
    if spacing == Spacing::IgnoreChanges {
        command.arg("--ignore-space-change");
    }
    command
        .env_clear()
        .env("LANG", "C")
        .current_dir("/")
        .args([
            "--text",
            "--unified=3",
            "--label=before",
            "--label=after",
            "--",
            "-",
            &format!("/proc/self/fd/{fd}"),
        ])
        .stdin(memory(before)?)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    guard::confine(&mut command, deadline)?;
    // SAFETY: after close_range(CLOEXEC) permit exactly the additional
    // anonymous file in the child. The parent holds it throughout collect.
    unsafe {
        command.pre_exec(move || {
            if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        });
    }
    // GNU diff exits 1 for differences, 2 for errors.
    diff::unified(working::collect(command)?, spacing)
}

pub(super) fn patch(
    git: &Git<'_>,
    before: Option<&Object>,
    after: Option<Content>,
    spacing: Spacing,
) -> Result<(&'static str, Option<String>), Refusal> {
    let left = before.map(|obj| blob::load(git, obj)).transpose()?;
    for content in [left.as_ref(), after.as_ref()].into_iter().flatten() {
        if content.text.is_none() {
            return Ok((content.kind, None));
        }
    }
    match (left.and_then(|x| x.text), after.and_then(|x| x.text)) {
        (Some(a), Some(b)) => unified(git.deadline, &a, &b, spacing),
        (None, Some(b)) => diff::single_side(&b, true),
        (Some(a), None) => diff::single_side(&a, false),
        (None, None) => Err(Refusal::Missing),
    }
}
