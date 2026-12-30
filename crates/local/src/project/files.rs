//! The Files reader and creator share path confinement and version evidence.
//! Creation never opens a destination for writing, even if it already exists.
use super::*;
use base64::{Engine, engine::general_purpose::STANDARD};
use std::{
    ffi::{CStr, CString},
    fs::Metadata,
    os::fd::FromRawFd,
};

pub const MAX_TEXT: usize = 64 << 10;

pub fn display_control(c: char) -> bool {
    c.is_control()
        || matches!(c, '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
}

pub fn decode(key: &FileKey) -> Result<CString, Refusal> {
    let raw = STANDARD.decode(&key.path).map_err(|_| Refusal::Invalid)?;
    if raw.len() >= 4096
        || raw
            .split(|c| *c == b'/')
            .any(|part| matches!(part, b"" | b"." | b".." | b".git"))
    {
        return Err(Refusal::Invalid);
    }
    CString::new(raw).map_err(|_| Refusal::Invalid)
}

pub fn version(m: &Metadata) -> (u64, u64, u64, i64, i64, i64, i64) {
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

fn digest(value: impl Serialize) -> Result<sha2::digest::Output<Sha256>, Refusal> {
    let mut hash = Sha256::new();
    serde_json::to_writer(&mut hash, &value).map_err(|_| Refusal::Invalid)?;
    Ok(hash.finalize())
}

pub fn hash(value: impl Serialize) -> Result<String, Refusal> {
    Ok(format!("sha256:{:x}", digest(value)?))
}

pub fn file_version(project: ProjectId, path: &str, meta: &Metadata) -> Result<String, Refusal> {
    hash(("file", project, path, version(meta)))
}

pub fn created(meta: &Metadata) -> Result<Duration, Refusal> {
    meta.created()
        .ok()
        .and_then(|v| v.duration_since(UNIX_EPOCH).ok())
        .ok_or(Refusal::Unsupported)
}

pub fn stamp(project: &Project, path: &str, meta: &Metadata) -> Result<String, Refusal> {
    if meta.is_dir() {
        // A folder key survives ordinary edits. A creation review, unlike the
        // key, also needs the revision of the directory's contents.
        hash((
            "folder",
            project.id,
            path,
            meta.dev(),
            meta.ino(),
            created(meta)?,
        ))
    } else {
        file_version(project.id, path, meta)
    }
}

fn open_at(root: &File, path: &CStr, flags: i32, mode: u64) -> io::Result<File> {
    // SAFETY: open_how consists of integer fields. Unused fields must be zero.
    let mut how: libc::open_how = unsafe { std::mem::zeroed() };
    how.flags = (flags | libc::O_CLOEXEC) as u64;
    how.mode = mode;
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
        return Err(io::Error::last_os_error());
    }
    // SAFETY: successful openat2 transferred a new descriptor to this call.
    Ok(unsafe { File::from_raw_fd(fd as i32) })
}

pub fn beneath(root: &File, path: &CStr) -> Result<File, Refusal> {
    open_at(root, path, libc::O_PATH, 0).map_err(|e| match e.raw_os_error() {
        Some(libc::ENOENT) => Refusal::Missing,
        Some(libc::ENOSYS | libc::EINVAL) => Refusal::Unsupported,
        Some(libc::EAGAIN) => Refusal::Stale,
        _ => Refusal::Denied,
    })
}

fn directory(
    project: &Project,
    draft: &FileDraft,
    path: Option<&CStr>,
) -> Result<(File, Metadata), Refusal> {
    let root = pin(project)?;
    // A directory FD, not O_PATH, is required to make the eventual link durable.
    let dir = open_at(
        &root,
        path.unwrap_or(c"."),
        libc::O_RDONLY | libc::O_DIRECTORY,
        0,
    )
    .map_err(|e| match e.raw_os_error() {
        Some(libc::ENOSYS | libc::EINVAL) => Refusal::Unsupported,
        Some(libc::EACCES | libc::EPERM) => Refusal::Denied,
        _ => Refusal::Stale,
    })?;
    let meta = dir.metadata().map_err(|_| Refusal::Denied)?;
    if let Some(key) = &draft.folder
        && stamp(project, &key.path, &meta)? != key.version
    {
        return Err(Refusal::Stale);
    }
    // SAFETY: geteuid has no preconditions.
    if meta.uid() != unsafe { libc::geteuid() } || meta.mode() & 0o722 != 0o700 {
        return Err(Refusal::Denied);
    }
    // Mode bits alone don't detect a read-only mount. Check effective access
    // on the same descriptor without probing by writing anything.
    // SAFETY: the directory FD and empty C string are valid for this call.
    if unsafe {
        libc::syscall(
            libc::SYS_faccessat2,
            dir.as_raw_fd(),
            c"".as_ptr(),
            libc::R_OK | libc::W_OK | libc::X_OK,
            libc::AT_EMPTY_PATH | libc::AT_EACCESS,
        )
    } != 0
    {
        return Err(match io::Error::last_os_error().raw_os_error() {
            Some(libc::ENOSYS | libc::EINVAL) => Refusal::Unsupported,
            _ => Refusal::Denied,
        });
    }
    Ok((dir, meta))
}

fn vacant(dir: &File, name: &CStr) -> Result<(), Refusal> {
    // O_PATH | O_NOFOLLOW observes even a dangling link, without opening
    // any file, FIFO or device for I/O. Only ENOENT proves absence.
    match open_at(dir, name, libc::O_PATH | libc::O_NOFOLLOW, 0) {
        Ok(_) => Err(Refusal::Conflict),
        Err(e) => match e.raw_os_error() {
            Some(libc::ENOENT) => Ok(()),
            Some(libc::ELOOP | libc::EXDEV) => Err(Refusal::Conflict),
            Some(libc::EAGAIN) => Err(Refusal::Stale),
            _ => Err(Refusal::Denied),
        },
    }
}

fn revision(meta: &Metadata) -> Result<[u8; 32], Refusal> {
    Ok(digest((version(meta), meta.mode(), meta.uid(), meta.gid()))?.into())
}

pub struct Prepared<'a> {
    project: &'a Project,
    draft: &'a FileDraft,
    dir: File,
    folder: Option<CString>,
    name: CString,
    revision: [u8; 32],
}

pub fn prepare<'a>(project: &'a Project, draft: &'a FileDraft) -> Result<Prepared<'a>, Refusal> {
    if draft.text.len() > MAX_TEXT {
        return Err(Refusal::Exhausted);
    }
    let name = &draft.name;
    if matches!(name.as_str(), "" | "." | "..")
        || name.len() > 255
        || name.eq_ignore_ascii_case(".git")
        || name.contains('/')
        || name.chars().any(display_control)
        || draft.text.contains('\0')
    {
        return Err(Refusal::Invalid);
    }
    let folder = draft.folder.as_ref().map(decode).transpose()?;
    if let Some(path) = &folder
        && (path.as_bytes().len() + 1 + name.len() >= 4096
            || path
                .as_bytes()
                .split(|b| *b == b'/')
                .any(|part| part.eq_ignore_ascii_case(b".git")))
    {
        return Err(Refusal::Invalid);
    }
    let name = CString::new(name.as_bytes()).map_err(|_| Refusal::Invalid)?;
    let (dir, meta) = directory(project, draft, folder.as_deref())?;
    vacant(&dir, &name)?;
    Ok(Prepared {
        dir,
        folder,
        name,
        revision: revision(&meta)?,
        project,
        draft,
    })
}

fn staging_error(error: io::Error) -> Refusal {
    match error.raw_os_error() {
        Some(libc::ENOSPC | libc::EDQUOT) => Refusal::Exhausted,
        Some(libc::EACCES | libc::EPERM | libc::EROFS) => Refusal::Denied,
        Some(libc::EOPNOTSUPP | libc::EISDIR | libc::EINVAL) => Refusal::Unsupported,
        _ => Refusal::Offline,
    }
}

impl Prepared<'_> {
    pub fn revision(&self) -> [u8; 32] {
        self.revision
    }

    fn recheck(&self) -> Result<(), Refusal> {
        let (dir, meta) = directory(self.project, self.draft, self.folder.as_deref())?;
        vacant(&dir, &self.name)?;
        if revision(&meta)? != self.revision {
            return Err(Refusal::Stale);
        }
        Ok(())
    }

    /// Only after durable reservation. Never expose a partial write or replace
    /// an entry, and do not attempt to unlink anything on an uncertain outcome.
    pub fn publish(self) -> Result<String, Refusal> {
        self.recheck()?;
        let mut file = open_at(&self.dir, c".", libc::O_TMPFILE | libc::O_WRONLY, 0o600)
            .map_err(staging_error)?;
        file.write_all(self.draft.text.as_bytes())
            .and_then(|()| file.sync_all())
            .map_err(staging_error)?;
        let written = file.metadata().map_err(staging_error)?;
        // SAFETY: geteuid has no preconditions.
        if !written.is_file()
            || written.nlink() != 0
            || written.uid() != unsafe { libc::geteuid() }
            || written.mode() & 0o7777 != 0o600
            || written.len() != self.draft.text.len() as u64
        {
            return Err(Refusal::Denied);
        }
        let source = CString::new(descriptor(&file)).map_err(|_| Refusal::Invalid)?;
        self.recheck()?;
        // SAFETY: only the procfs reference to our still-open file is followed.
        // Both strings and descriptors live through the no-replace linkat.
        if unsafe {
            libc::linkat(
                libc::AT_FDCWD,
                source.as_ptr(),
                self.dir.as_raw_fd(),
                self.name.as_ptr(),
                libc::AT_SYMLINK_FOLLOW,
            )
        } != 0
        {
            return Err(match io::Error::last_os_error().raw_os_error() {
                Some(libc::EEXIST) => Refusal::Conflict,
                Some(libc::EACCES | libc::EPERM | libc::EROFS) => Refusal::Denied,
                Some(libc::ENOSPC | libc::EDQUOT | libc::EMLINK) => Refusal::Exhausted,
                _ => Refusal::Unknown,
            });
        }
        self.verify(&file, &written).map_err(|_| Refusal::Unknown)
    }

    fn verify(self, file: &File, written: &Metadata) -> Result<String, Refusal> {
        // Link changes ctime and nlink. Compare the complete *linked* version
        // against a fresh lookup under the saved root after syncing the name.
        let linked = file.metadata();
        self.dir.sync_all().map_err(|_| Refusal::Unknown)?;
        let linked = linked.map_err(|_| Refusal::Unknown)?;
        let (dir, _) = directory(self.project, self.draft, self.folder.as_deref())?;
        let current = beneath(&dir, &self.name)?
            .metadata()
            .map_err(|_| Refusal::Unknown)?;
        if linked.nlink() != 1
            || current.nlink() != 1
            || current.mode() != written.mode()
            || current.uid() != written.uid()
            || current.len() != written.len()
            || current.mtime() != written.mtime()
            || current.mtime_nsec() != written.mtime_nsec()
            || version(&linked) != version(&current)
        {
            return Err(Refusal::Unknown);
        }
        let path = match self.folder {
            Some(folder) => {
                let mut path = folder.into_bytes();
                path.push(b'/');
                path.extend_from_slice(self.name.as_bytes());
                STANDARD.encode(path)
            }
            None => STANDARD.encode(self.name.as_bytes()),
        };
        file_version(self.project.id, &path, &current)
    }
}
