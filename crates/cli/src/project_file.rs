//! Hold a regular file by descriptor before opening any content. Re-resolve
//! the original relative name after the read: a rename leaves old FDs valid.
use super::bounded_request;
use base64::{Engine, engine::general_purpose::STANDARD};
use gentrix_local::project::{
    self,
    files::{MAX_TEXT, beneath, display_control, version},
};
use gentrix_protocol::{Refusal, Revision};
use serde::Serialize;
use std::io::Read;
use std::{
    ffi::CStr,
    fs::{File, Metadata, OpenOptions},
    os::unix::fs::{MetadataExt, OpenOptionsExt},
};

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
                    if c == '\\' || display_control(c) {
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
    bounded_request(8192)
}

// A 64 KiB text can occupy six times its byte count after JSON escaping.
// Leave room for version evidence and two full base64 paths as well.
pub(crate) fn text_request<T: serde::de::DeserializeOwned>() -> Result<T, Refusal> {
    bounded_request(416 << 10)
}

#[derive(Serialize)]
pub(crate) struct Content {
    pub(crate) size: Revision,
    pub(crate) kind: &'static str,
    #[serde(rename = "content")]
    pub(crate) text: Option<String>,
}

fn bounded(
    size: u64,
    limit: usize,
    load: impl FnOnce() -> Result<Vec<u8>, Refusal>,
) -> Result<Option<Vec<u8>>, Refusal> {
    if size > limit as u64 {
        return Ok(None);
    }
    let bytes = load()?;
    if bytes.len() as u64 != size {
        return Err(Refusal::Stale);
    }
    Ok(Some(bytes))
}

fn utf8_text(bytes: Vec<u8>) -> Option<String> {
    String::from_utf8(bytes).ok().filter(|s| !s.contains('\0'))
}

impl Content {
    pub(crate) fn read(
        size: u64,
        load: impl FnOnce() -> Result<Vec<u8>, Refusal>,
    ) -> Result<Self, Refusal> {
        let (kind, text) = match bounded(size, MAX_TEXT, load)? {
            None => ("too_large", None),
            Some(bytes) => match utf8_text(bytes) {
                Some(text) => ("text", Some(text)),
                None => ("binary", None),
            },
        };
        Ok(Self {
            size: Revision(size),
            kind,
            text,
        })
    }
}

pub(crate) struct Regular<'a> {
    path: &'a CStr,
    handle: File,
    pub(crate) before: Metadata,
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

    fn load(&self) -> Result<Vec<u8>, Refusal> {
        let size = self.before.len();
        let mut data = Vec::with_capacity(size as usize + 1);
        self.open()?
            .take(size + 1)
            .read_to_end(&mut data)
            .map_err(|_| Refusal::Offline)?;
        Ok(data)
    }

    pub(crate) fn content(&self) -> Result<Content, Refusal> {
        Content::read(self.before.len(), || self.load())
    }

    pub(crate) fn bytes(&self) -> Result<Vec<u8>, Refusal> {
        bounded(self.before.len(), MAX_TEXT, || self.load())?.ok_or(Refusal::Exhausted)
    }

    pub(crate) fn format_source(&self) -> Result<Vec<u8>, Refusal> {
        const MAX_FORMAT_SOURCE: usize = 8 << 20;
        bounded(self.before.len(), MAX_FORMAT_SOURCE, || self.load())?.ok_or(Refusal::Exhausted)
    }

    pub(crate) fn table_source(&self) -> Result<Vec<u8>, Refusal> {
        utf8_text(self.format_source()?)
            .map(String::into_bytes)
            .ok_or(Refusal::Unsupported)
    }

    pub(crate) fn verify(&self, root: &File) -> Result<(), Refusal> {
        let after = Self::pin(root, self.path).map_err(|_| Refusal::Stale)?;
        if version(&self.before) != version(&after.before) {
            return Err(Refusal::Stale);
        }
        Ok(())
    }
}
