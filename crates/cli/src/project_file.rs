//! Hold a regular file by descriptor before opening any content. Re-resolve
//! the original relative name after the read: a rename leaves old FDs valid.
use base64::{Engine, engine::general_purpose::STANDARD};
use gentrix_local::project;
use gentrix_protocol::{Refusal, Revision};
use serde::Serialize;
use std::io::Read;
use std::{
    ffi::CStr,
    fs::{File, Metadata, OpenOptions},
    io,
    os::{
        fd::{AsRawFd, FromRawFd},
        unix::fs::{MetadataExt, OpenOptionsExt},
    },
};

pub(crate) const MAX_TEXT: usize = 64 << 10;

#[derive(Serialize)]
pub(crate) struct Name {
    pub(crate) display: String,
    pub(crate) bytes: String,
}

impl Name {
    pub(crate) fn new(path: &[u8]) -> Result<Self, Refusal> {
        if path.is_empty()
            || path.starts_with(b"/")
            || path
                .strip_suffix(b"/")
                .unwrap_or(path)
                .split(|b| *b == b'/')
                .any(|s| matches!(s, b"" | b"." | b".."))
        {
            return Err(Refusal::Invalid);
        }
        Ok(Self {
            display: Self::display(path),
            bytes: STANDARD.encode(path),
        })
    }

    pub(crate) fn display(path: &[u8]) -> String {
        match std::str::from_utf8(path) {
            Ok(s) => {
                let mut out = String::with_capacity(s.len());
                for c in s.chars() {
                    if c == '\\'
                        || c.is_control()
                        || matches!(c, '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
                    {
                        out.extend(c.escape_default());
                    } else {
                        out.push(c);
                    }
                }
                out
            }
            Err(_) => path.escape_ascii().to_string(),
        }
    }
}

pub(crate) fn request<T: serde::de::DeserializeOwned>() -> Result<T, Refusal> {
    let mut input = Vec::new();
    io::stdin()
        .take(8193)
        .read_to_end(&mut input)
        .map_err(|_| Refusal::Invalid)?;
    if input.len() > 8192 {
        return Err(Refusal::Exhausted);
    }
    if input.trim_ascii_start().first() != Some(&b'{') {
        return Err(Refusal::Invalid);
    }
    serde_json::from_slice(&input).map_err(|_| Refusal::Invalid)
}

#[derive(Serialize)]
pub(crate) struct Content {
    pub(crate) size: Revision,
    pub(crate) kind: &'static str,
    #[serde(rename = "content")]
    pub(crate) text: Option<String>,
}

impl Content {
    pub(crate) fn read(
        size: u64,
        load: impl FnOnce() -> Result<Vec<u8>, Refusal>,
    ) -> Result<Self, Refusal> {
        let (kind, text) = if size > MAX_TEXT as u64 {
            ("too_large", None)
        } else {
            let bytes = load()?;
            if bytes.len() as u64 != size {
                return Err(Refusal::Stale);
            }
            match String::from_utf8(bytes) {
                Ok(text) if !text.contains('\0') => ("text", Some(text)),
                _ => ("binary", None),
            }
        };
        Ok(Self {
            size: Revision(size),
            kind,
            text,
        })
    }
}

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

pub(crate) fn beneath(root: &File, path: &CStr) -> Result<File, Refusal> {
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
    Ok(unsafe { File::from_raw_fd(fd as i32) })
}

impl<'a> Regular<'a> {
    pub(crate) fn pin(root: &File, path: &'a CStr) -> Result<Self, Refusal> {
        let handle = beneath(root, path)?;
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

    pub(crate) fn content(&self) -> Result<Content, Refusal> {
        let size = self.before.len();
        Content::read(size, || {
            let mut data = Vec::with_capacity(size as usize + 1);
            self.open()?
                .take(size + 1)
                .read_to_end(&mut data)
                .map_err(|_| Refusal::Offline)?;
            Ok(data)
        })
    }

    pub(crate) fn verify(&self, root: &File) -> Result<(), Refusal> {
        let after = Self::pin(root, self.path).map_err(|_| Refusal::Stale)?;
        if version(&self.before) != version(&after.before) {
            return Err(Refusal::Stale);
        }
        Ok(())
    }
}
