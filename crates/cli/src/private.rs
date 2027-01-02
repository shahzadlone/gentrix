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

pub(super) mod creation;
pub(super) mod usage;

const DESKTOP: &str = "gentrix-desktop";
const OUTPUT: &str = "gentrix-output";
const OUTPUT_LIMIT: u64 = 384 << 10;

#[derive(Clone, Copy)]
pub(super) struct Kind {
    name: &'static str,
    limit: u64,
}

pub(super) const SNOOZES: Kind = Kind {
    name: "question-snoozes",
    limit: 32 << 10,
};
pub(super) const READS: Kind = Kind {
    name: "request-reads",
    limit: 64 << 10,
};
pub(super) const TURN_READS: Kind = Kind {
    name: "turn-reads",
    limit: 64 << 10,
};
pub(super) const CLONES: Kind = Kind {
    name: "project-clones",
    limit: 48 << 10,
};
pub(super) const PROJECT_INITS: Kind = Kind {
    name: "project-inits",
    limit: 48 << 10,
};
pub(super) const PROJECT_FOLDERS: Kind = Kind {
    name: "project-folders",
    limit: 48 << 10,
};
pub(super) const SCRATCH: Kind = Kind {
    name: "scratch-folders",
    limit: 48 << 10,
};
pub(super) const DISPOSITION: Kind = Kind {
    name: "task-disposition",
    limit: 64 << 10,
};
pub(super) const ORGANIZATION: Kind = Kind {
    name: "project-organization",
    limit: 128 << 10,
};
pub(super) const ROUTES: Kind = Kind {
    name: "route-bindings",
    limit: 128 * 1024,
};
pub(super) const FOCUS: Kind = Kind {
    name: "recovery-focus",
    // One mark, including at most 127 full-width fork IDs and shares.
    limit: 8 << 10,
};
pub(super) const STARTING_FOLDER: Kind = Kind {
    name: "starting-folder",
    // Source and resolved paths, each under PATH_MAX, including JSON escapes.
    limit: 17 << 10,
};
pub(super) const GUIDE: Kind = Kind {
    name: "guide",
    limit: 256,
};
pub(super) const MAP: Kind = Kind {
    name: "session-map",
    limit: 24 << 20,
};
pub(super) const OMP_LINKS: Kind = Kind {
    name: "omp-links",
    limit: 4 << 20,
};
pub(super) const PROGRAMS: Kind = Kind {
    name: "program-presets",
    // 32 presets, their resolved paths and metadata, plus base64 and sealing.
    limit: 2 << 20,
};
pub(super) const SPACE_DRAFTS: Kind = Kind {
    name: "space-drafts",
    limit: 64 << 10,
};
pub(super) const REMINDERS: Kind = Kind {
    name: "reminders",
    limit: 128 << 10,
};

impl Kind {
    pub fn open(self) -> io::Result<Record> {
        Record::in_area(DESKTOP, self.name, self.limit, true)
    }

    pub fn try_open(self) -> io::Result<Record> {
        Record::in_area(DESKTOP, self.name, self.limit, false)
    }
}

pub(super) fn state_home() -> io::Result<PathBuf> {
    env::var_os("XDG_STATE_HOME")
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|h| PathBuf::from(h).join(".local/state")))
        .ok_or_else(|| io::Error::other("set XDG_STATE_HOME"))
}

fn area_path(area: &str) -> io::Result<PathBuf> {
    Ok(state_home()?.join(area))
}

// Read an existing private area through one directory handle. A replacement
// while sampling (including during a keyring prompt) invalidates the result.
fn inspect_area<T>(
    area: &str,
    read: impl FnOnce(File, &fs::Metadata) -> T,
) -> io::Result<Option<T>> {
    let path = area_path(area)?;
    if !path.is_absolute() {
        return Err(io::Error::other("expected absolute path"));
    }
    let dir = match OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW)
        .open(&path)
    {
        Ok(file) => file,
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(e),
    };
    let root = dir.metadata()?;
    // SAFETY: geteuid has no preconditions.
    if root.uid() != unsafe { libc::geteuid() } || root.mode() & 0o077 != 0 {
        return Err(io::Error::other("Unsafe private directory"));
    }
    let result = read(dir, &root);
    let now = fs::symlink_metadata(path)?;
    if (now.dev(), now.ino(), now.mode(), now.uid())
        != (root.dev(), root.ino(), root.mode(), root.uid())
    {
        return Err(io::Error::other("Private directory changed"));
    }
    Ok(Some(result))
}

pub(super) struct Record {
    dir: File,
    root: PathBuf,
    name: &'static str,
    limit: u64,
}

impl Record {
    // Never hold the desktop metadata lock while waiting for Secret Service.
    pub fn output() -> io::Result<Self> {
        Self::in_area(OUTPUT, "vault", OUTPUT_LIMIT, true)
    }

    pub fn inspect_output<T>(read: impl FnOnce(&mut Self) -> T) -> io::Result<Option<T>> {
        inspect_area(OUTPUT, |dir, _| {
            dir.try_lock_shared()?;
            Ok(read(&mut Self::at(dir, "vault", OUTPUT_LIMIT)))
        })?
        .transpose()
    }

    fn in_area(area: &str, name: &'static str, limit: u64, wait: bool) -> io::Result<Self> {
        let path = area_path(area)?;
        gentrix_local::private_dir(&path)?;
        let dir = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_DIRECTORY)
            .open(path)?;
        if wait {
            dir.lock()?;
        } else {
            dir.try_lock()?;
        }
        let meta = dir.metadata()?;
        // SAFETY: geteuid has no preconditions.
        if meta.uid() != unsafe { libc::geteuid() } || meta.mode() & 0o077 != 0 {
            return Err(io::Error::other("Unsafe private directory"));
        }
        Ok(Self::at(dir, name, limit))
    }

    fn at(dir: File, name: &'static str, limit: u64) -> Self {
        let root = PathBuf::from(format!("/proc/self/fd/{}", dir.as_raw_fd()));
        Self {
            dir,
            root,
            name,
            limit,
        }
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
