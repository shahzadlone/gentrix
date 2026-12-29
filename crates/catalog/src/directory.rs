use super::invalid_store;
use std::ffi::CString;
use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{self, Error, ErrorKind, Read, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

const FORMAT: &[u8] = b"gentrix-catalog-v1\n";

pub(super) struct Directory {
    pub lock: File,
    root: PathBuf,
    pub fresh: bool,
}

impl Directory {
    pub fn lock(dir: &Path) -> io::Result<Self> {
        match DirBuilder::new().mode(0o700).create(dir) {
            Ok(()) => File::open(dir.join(".."))?.sync_all()?,
            Err(e) if e.kind() == ErrorKind::AlreadyExists => (),
            Err(e) => return Err(e),
        }
        let lock = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_DIRECTORY)
            .open(dir)?;
        let meta = lock.metadata()?;
        // geteuid has no preconditions. Reject, rather than chmod, a foreign store.
        if meta.uid() != unsafe { libc::geteuid() } || meta.mode() & 0o077 != 0 {
            return Err(Error::new(
                ErrorKind::PermissionDenied,
                "catalog directory is not private",
            ));
        }
        lock.try_lock()?;
        // Anchor every open to the locked directory, even if its path is renamed.
        let root = PathBuf::from(format!("/proc/self/fd/{}", lock.as_raw_fd()));
        let fresh = fs::read_dir(&root)?.next().transpose()?.is_none();
        if !fresh {
            let format = root.join("format");
            let store = root.join("store");
            let metadata = |path: &Path| {
                path.symlink_metadata().map_err(|error| {
                    if error.kind() == ErrorKind::NotFound {
                        invalid_store()
                    } else {
                        error
                    }
                })
            };
            if !metadata(&format)?.is_file()
                || !metadata(&store)?.is_dir()
                || fs::read_dir(store)?.next().transpose()?.is_none()
            {
                return Err(invalid_store());
            }
            let mut marker = Vec::new();
            File::open(format)?
                .take(FORMAT.len() as u64 + 1)
                .read_to_end(&mut marker)?;
            if marker != FORMAT {
                return Err(invalid_store());
            }
        }
        Ok(Self { lock, root, fresh })
    }

    pub fn database(&self) -> io::Result<CString> {
        CString::new(self.root.join("store").as_os_str().as_encoded_bytes())
            .map_err(|e| Error::new(ErrorKind::InvalidInput, e))
    }

    // Only a complete first initialization gets a format marker. An interrupted
    // creation, missing database or unsupported version is not a fresh install.
    pub fn seal(&self) -> io::Result<()> {
        File::open(self.root.join("store"))?.sync_all()?;
        let mut file = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(self.root.join("format"))?;
        file.write_all(FORMAT)?;
        file.sync_all()?;
        self.lock.sync_all()
    }
}
