//! Hold a regular file by descriptor before opening any content. Re-resolve
//! the original relative name after the read: a rename leaves old FDs valid.
use gentrix_local::project;
use gentrix_protocol::Refusal;
use std::{
    ffi::CStr,
    fs::{File, Metadata, OpenOptions},
    io,
    os::{
        fd::{AsRawFd, FromRawFd},
        unix::fs::{MetadataExt, OpenOptionsExt},
    },
};

pub(crate) fn version(m: &Metadata) -> (u64, u64, u64, i64, i64, i64, i64) {
    (
        m.dev(),
        m.ino(),
        m.len(),
        m.mtime(),
        m.mtime_nsec(),
        m.ctime(),
        m.ctime_nsec(),
    )
}

pub(crate) struct Regular<'a> {
    path: &'a CStr,
    handle: File,
    pub(crate) before: Metadata,
}

impl<'a> Regular<'a> {
    pub(crate) fn pin(root: &File, path: &'a CStr) -> Result<Self, Refusal> {
        // SAFETY: open_how consists of integer fields. Unused fields must be zero.
        let mut how: libc::open_how = unsafe { std::mem::zeroed() };
        how.flags = (libc::O_PATH | libc::O_CLOEXEC) as u64;
        how.resolve = libc::RESOLVE_BENEATH | libc::RESOLVE_NO_SYMLINKS | libc::RESOLVE_NO_XDEV;
        // SAFETY: the descriptor and NUL-terminated path live through the syscall.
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
        let handle = unsafe { File::from_raw_fd(fd as i32) };
        let before = handle.metadata().map_err(|_| Refusal::Denied)?;
        if !before.is_file() || before.nlink() != 1 {
            return Err(Refusal::Denied);
        }
        Ok(Self {
            path,
            handle,
            before,
        })
    }

    pub(crate) fn open(&self) -> Result<File, Refusal> {
        OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOATIME | libc::O_NONBLOCK)
            .open(project::descriptor(&self.handle))
            .map_err(|_| Refusal::Denied)
    }

    pub(crate) fn verify(&self, root: &File) -> Result<(), Refusal> {
        let after = Self::pin(root, self.path).map_err(|_| Refusal::Stale)?;
        if version(&self.before) != version(&after.before) {
            return Err(Refusal::Stale);
        }
        Ok(())
    }
}
