//! A reviewed source replacement, never an implicit rewrite on read. Resolve
//! a managed symlink before staging, and check it again under the writer lock.
use super::*;
use std::{
    fs::{self, DirBuilder, File, OpenOptions},
    io::{ErrorKind, Write},
    os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt},
};

pub(super) const LIMIT: u64 = 256 * 1024;

fn bounded(reader: impl Read) -> io::Result<String> {
    let mut bytes = Vec::new();
    reader.take(LIMIT + 1).read_to_end(&mut bytes)?;
    if bytes.len() > LIMIT as usize {
        return Err(error("profile exceeds 256 KiB"));
    }
    String::from_utf8(bytes).map_err(|_| error("profile must be UTF-8"))
}

fn read(path: &Path) -> io::Result<String> {
    let file = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)?;
    if !file.metadata()?.is_file() {
        return Err(error("expected a regular TOML file"));
    }
    bounded(file)
}

pub(super) fn proposal(source: &str) -> io::Result<String> {
    if source == "-" {
        bounded(io::stdin().lock())
    } else {
        read(&fs::canonicalize(source)?)
    }
}

pub(super) fn default_path() -> io::Result<PathBuf> {
    env::var_os("XDG_CONFIG_HOME")
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|home| PathBuf::from(home).join(".config")))
        .filter(|root| root.is_absolute())
        .map(|root| root.join("gentrix/gentrix.toml"))
        .ok_or_else(|| error("set XDG_CONFIG_HOME to an absolute directory"))
}

fn destination(path: &Path) -> io::Result<PathBuf> {
    match fs::symlink_metadata(path) {
        Ok(_) => {
            fs::canonicalize(path).map_err(|e| error(format!("cannot resolve profile target: {e}")))
        }
        Err(e) if e.kind() == ErrorKind::NotFound => {
            let mut missing = Vec::new();
            let mut ancestor = path;
            while !ancestor.try_exists()? {
                missing.push(
                    ancestor
                        .file_name()
                        .ok_or_else(|| error("invalid profile path"))?,
                );
                ancestor = ancestor
                    .parent()
                    .ok_or_else(|| error("invalid profile directory"))?;
            }
            let mut resolved = fs::canonicalize(ancestor)?;
            resolved.extend(missing.into_iter().rev());
            Ok(resolved)
        }
        Err(e) => Err(e),
    }
}

pub(super) struct Source {
    pub path: PathBuf,
    pub current: Option<String>,
}

impl Source {
    pub fn load(path: &Path) -> io::Result<Self> {
        let path = destination(path)?;
        let current = match read(&path) {
            Ok(text) => Some(text),
            Err(e) if e.kind() == ErrorKind::NotFound => None,
            Err(e) => return Err(e),
        };
        Ok(Self { path, current })
    }

    fn backup(&self, kind: &str) -> PathBuf {
        let mut name = std::ffi::OsString::from(".");
        name.push(self.path.file_name().unwrap());
        name.push(format!(".gentrix-{kind}"));
        self.path.with_file_name(name)
    }

    pub fn previous(&self) -> io::Result<Option<String>> {
        match read(&self.backup("previous")) {
            Ok(text) => Ok(Some(text)),
            Err(e) if e.kind() == ErrorKind::NotFound => Ok(None),
            Err(e) => Err(e),
        }
    }

    pub fn accepted(&self) -> io::Result<String> {
        read(&self.backup("accepted"))
    }

    pub fn plan(&self, candidate: &str, rollback: bool) -> String {
        let mut digest = Sha256::new()
            .chain_update(b"gentrix.review.v1\0")
            .chain_update([rollback as u8, self.current.is_some() as u8]);
        for part in [
            self.path.as_os_str().as_encoded_bytes(),
            self.current.as_deref().unwrap_or_default().as_bytes(),
            candidate.as_bytes(),
        ] {
            digest.update((part.len() as u64).to_be_bytes());
            digest.update(part);
        }
        format!("{:x}", digest.finalize())
    }

    pub fn source_unchanged(&self, candidate: &str) -> bool {
        self.current.as_deref() == Some(candidate)
    }

    pub fn publish(&self, requested: &Path, candidate: &str) -> io::Result<()> {
        let parent = self
            .path
            .parent()
            .ok_or_else(|| error("invalid profile directory"))?;
        if !parent.try_exists()? {
            DirBuilder::new()
                .mode(0o700)
                .recursive(true)
                .create(parent)?;
        }
        let lock = File::open(parent)?;
        lock.try_lock()
            .map_err(|_| error("profile writer busy; review again"))?;
        let check = || {
            let actual = Self::load(requested)?;
            if actual.path != self.path || actual.current != self.current {
                return Err(error("profile changed; review again"));
            }
            Ok(())
        };
        check()?;
        if self.current.is_some() {
            writable(&self.path)?;
        }
        let accepted = self.backup("accepted");
        check_backup(&accepted)?;
        if self.source_unchanged(candidate) {
            // A valid external edit is live but not yet approved for recovery.
            // Do not replace the user's file or consume their rollback point.
            if self.accepted().is_ok_and(|text| text == candidate) {
                return Ok(());
            }
            check()?;
            replace(&accepted, candidate, false)?;
            return lock.sync_all();
        }
        let previous = self.backup("previous");
        check_backup(&previous)?;
        // Keep the exact prior file, including comments and line endings. A
        // crash before replacement leaves the original as the only authority.
        let prior = self.current.as_deref().unwrap_or(MINIMAL);
        replace(&previous, prior, false)?;
        lock.sync_all()?;
        check()?;
        replace(&self.path, candidate, self.current.is_none())?;
        lock.sync_all()
            .and_then(|()| replace(&accepted, candidate, false))
            .and_then(|()| lock.sync_all())
            .map_err(|e| {
                error(format!(
                    "profile replaced; recovery sync failed ({e}); inspect before retrying"
                ))
            })
    }
}

fn check_backup(path: &Path) -> io::Result<()> {
    match path.symlink_metadata() {
        Ok(_) => writable(path),
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(()),
        Err(e) => Err(e),
    }
}

fn writable(path: &Path) -> io::Result<()> {
    let meta = path.symlink_metadata()?;
    // SAFETY: geteuid has no preconditions.
    if !meta.is_file()
        || meta.uid() != unsafe { libc::geteuid() }
        || meta.mode() & 0o200 == 0
        || meta.nlink() != 1
    {
        return Err(error("unsafe or read-only profile; export a copy instead"));
    }
    Ok(())
}

fn replace(path: &Path, source: &str, create_only: bool) -> io::Result<()> {
    let temp = path.with_file_name(format!(".gentrix-{}.tmp", Client::operation_id()?));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&temp)?;
    let result = (|| {
        file.write_all(source.as_bytes())?;
        file.sync_all()?;
        if create_only {
            fs::hard_link(&temp, path)
        } else {
            fs::rename(&temp, path)
        }
    })();
    if create_only || result.is_err() {
        let _ = fs::remove_file(temp);
    }
    result
}
