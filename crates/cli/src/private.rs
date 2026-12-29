//! Device-local metadata. Lock the private directory, not a replaceable file.
use serde::{Serialize, de::DeserializeOwned};
use sha2::{Digest, Sha256};
use std::{
    env,
    fs::{self, File, OpenOptions},
    io::{self, ErrorKind, Read, Write},
    os::{
        fd::AsRawFd,
        unix::fs::{MetadataExt, OpenOptionsExt},
    },
    path::PathBuf,
};

pub(super) struct Record {
    dir: File,
    root: PathBuf,
    name: &'static str,
    limit: u64,
}

impl Record {
    pub fn open(name: &'static str, limit: u64) -> io::Result<Self> {
        Self::in_area("gentrix-desktop", name, limit)
    }

    // Never hold the desktop metadata lock while waiting for Secret Service.
    pub fn output() -> io::Result<Self> {
        Self::in_area("gentrix-output", "vault", 384 << 10)
    }

    fn in_area(area: &str, name: &'static str, limit: u64) -> io::Result<Self> {
        let path = env::var_os("XDG_STATE_HOME")
            .filter(|s| !s.is_empty())
            .map(PathBuf::from)
            .or_else(|| env::var_os("HOME").map(|h| PathBuf::from(h).join(".local/state")))
            .ok_or_else(|| io::Error::other("set XDG_STATE_HOME"))?
            .join(area);
        gentrix_local::private_dir(&path)?;
        let dir = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_DIRECTORY)
            .open(path)?;
        dir.lock()?;
        let root = PathBuf::from(format!("/proc/self/fd/{}", dir.as_raw_fd()));
        let meta = dir.metadata()?;
        // SAFETY: geteuid has no preconditions.
        if meta.uid() != unsafe { libc::geteuid() } || meta.mode() & 0o077 != 0 {
            return Err(io::Error::other("Unsafe private directory"));
        }
        Ok(Self {
            dir,
            root,
            name,
            limit,
        })
    }

    pub fn is_empty(&self) -> io::Result<bool> {
        Ok(fs::read_dir(&self.root)?.next().transpose()?.is_none())
    }

    pub fn select(&mut self, name: &'static str) {
        self.name = name;
    }

    pub fn identity(&self) -> io::Result<(u64, u64)> {
        let m = self.dir.metadata()?;
        Ok((m.dev(), m.ino()))
    }

    fn damaged(&self) -> io::Error {
        io::Error::other(format!(
            "Private {} damaged or unsupported; no changes made",
            self.name
        ))
    }

    pub fn read<T: DeserializeOwned>(&self) -> io::Result<Option<T>> {
        let file = match OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(self.root.join(self.name))
        {
            Err(e) if e.kind() == ErrorKind::NotFound => return Ok(None),
            result => result?,
        };
        let stat = file.metadata()?;
        if !stat.is_file()
            || stat.uid() != self.dir.metadata()?.uid()
            || stat.mode() & 0o077 != 0
            || stat.nlink() != 1
            || stat.len() > self.limit
        {
            return Err(self.damaged());
        }
        let mut bytes = Vec::with_capacity(stat.len() as usize);
        file.take(self.limit + 1).read_to_end(&mut bytes)?;
        let (seal, body) = bytes.split_at_checked(32).ok_or_else(|| self.damaged())?;
        if bytes.len() as u64 > self.limit || Sha256::digest(body)[..] != *seal {
            return Err(self.damaged());
        }
        serde_json::from_slice(body)
            .map(Some)
            .map_err(|_| self.damaged())
    }

    pub fn publish(&self, data: &impl Serialize) -> io::Result<()> {
        let stage = self.root.join(format!("{}.stage", self.name));
        // Under the directory lock this file never belongs to a live writer.
        match fs::remove_file(&stage) {
            Ok(()) => (),
            Err(e) if e.kind() == ErrorKind::NotFound => (),
            Err(e) => return Err(e),
        }
        let body = serde_json::to_vec(data)?;
        if body.len() as u64 + 32 > self.limit {
            return Err(self.damaged());
        }
        let mut file = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&stage)?;
        file.write_all(&Sha256::digest(&body))?;
        file.write_all(&body)?;
        file.sync_all()?;
        fs::rename(stage, self.root.join(self.name))?;
        self.dir.sync_all()?;
        File::open(self.root.join(".."))?.sync_all()
    }
}
