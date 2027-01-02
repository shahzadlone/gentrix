//! Read exact Git evidence. Only opt-in grouping inspects parent markers.
//! Never contact a remote or treat a snapshot as a write grant. Creating a
//! clone or empty repository requires independent review and reservation.
pub(super) mod branch;
pub(super) mod clone;
pub(super) mod grouping;
mod guard;
pub(super) mod init;
use super::*;
pub(super) mod staged;
pub(super) mod worktrees;
use gentrix_local::project;
use serde::Serialize;
use std::{
    fs::{self, File, OpenOptions},
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::{Path, PathBuf},
    process::{Command, Stdio},
};

fn catalog(client: &mut Client) -> Result<Vec<Project>, Refusal> {
    match client
        .request(Action::Projects {})
        .map_err(|_| Refusal::Offline)?
    {
        Outcome::Projects(projects) => Ok(projects),
        Outcome::Refused(reason) => Err(reason),
        _ => Err(Refusal::Invalid),
    }
}

fn publish_directory(
    source: &File,
    stage: &std::ffi::CStr,
    target: &File,
    name: &std::ffi::CStr,
) -> Result<(), Refusal> {
    use std::os::fd::AsRawFd;
    // SAFETY: both NUL-terminated names are single components relative
    // to the live, pinned directories. Never fall back to replacing a name.
    if unsafe {
        libc::renameat2(
            source.as_raw_fd(),
            stage.as_ptr(),
            target.as_raw_fd(),
            name.as_ptr(),
            libc::RENAME_NOREPLACE,
        )
    } < 0
    {
        return Err(match io::Error::last_os_error().raw_os_error() {
            Some(libc::EEXIST | libc::ENOTEMPTY) => Refusal::Conflict,
            Some(libc::ENOSYS | libc::EINVAL) => Refusal::Unsupported,
            _ => Refusal::StorageBlocked,
        });
    }
    Ok(())
}

#[derive(Serialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
struct Directory {
    path: String,
    identity: DirectoryIdentity,
}

#[derive(Serialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
struct Checkout {
    worktree: Directory,
    common: Directory,
    object_format: String,
    branch: Option<String>,
    commit: Option<String>,
}

impl Checkout {
    fn pin(&self, project: &Project) -> String {
        use sha2::{Digest, Sha256};
        let mut sha = Sha256::new();
        sha.update(b"gentrix.checkout.v1\0");
        sha.update(serde_json::to_vec(&(project, self)).unwrap());
        format!("{:x}", sha.finalize())
    }
}

fn directory(path: &Path) -> Result<Directory, Refusal> {
    let path = path.to_str().ok_or(Refusal::Unsupported)?;
    let (review, identity) = project::review(path.into())?;
    if review.root != path {
        return Err(Refusal::Stale);
    }
    let meta = fs::symlink_metadata(path).map_err(|_| Refusal::Stale)?;
    if !meta.is_dir() || meta.uid() != unsafe { libc::geteuid() } || meta.mode() & 0o022 != 0 {
        return Err(Refusal::Denied);
    }
    Ok(Directory {
        path: review.root,
        identity,
    })
}

fn pointer(path: &Path, prefix: &str) -> Result<PathBuf, Refusal> {
    let file = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NONBLOCK | libc::O_NOFOLLOW)
        .open(path)
        .map_err(|_| Refusal::Invalid)?;
    if !file.metadata().is_ok_and(|m| m.is_file()) {
        return Err(Refusal::Invalid);
    }
    let mut text = String::new();
    file.take(4112)
        .read_to_string(&mut text)
        .map_err(|_| Refusal::Invalid)?;
    let value = text
        .trim_end_matches(['\r', '\n'])
        .strip_prefix(prefix)
        .ok_or(Refusal::Invalid)?;
    if value.is_empty() || text.len() >= 4112 || value.chars().any(char::is_control) {
        return Err(Refusal::Invalid);
    }
    fs::canonicalize(path.parent().unwrap().join(value)).map_err(|_| Refusal::Stale)
}

// A gitfile by itself is not a worktree. Require both halves of Git's
// registration, including the backlink to this exact .git, before invoking Git.
fn layout(root: &str) -> Result<Option<(Directory, Directory)>, Refusal> {
    let marker = Path::new(root).join(".git");
    let meta = match fs::symlink_metadata(&marker) {
        Ok(meta) => meta,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(_) => return Err(Refusal::Denied),
    };
    let (admin, common) = if meta.is_dir() {
        if marker
            .join("commondir")
            .try_exists()
            .map_err(|_| Refusal::Denied)?
        {
            return Err(Refusal::Unsupported);
        }
        (marker.clone(), marker)
    } else if meta.is_file() {
        let admin = pointer(&marker, "gitdir: ")?;
        let common = pointer(&admin.join("commondir"), "")?;
        if admin.parent() != Some(&common.join("worktrees"))
            || pointer(&admin.join("gitdir"), "")? != marker
        {
            return Err(Refusal::Stale);
        }
        (admin, common)
    } else {
        return Err(Refusal::Denied);
    };
    Ok(Some((directory(&admin)?, directory(&common)?)))
}

struct Git<'a> {
    root: File,
    path: &'a str,
    identity: DirectoryIdentity,
    deadline: Instant,
}

impl<'a> Git<'a> {
    fn open(
        path: &'a str,
        identity: DirectoryIdentity,
        deadline: Instant,
    ) -> Result<Self, Refusal> {
        Ok(Self {
            root: project::pin_directory(path, identity)?,
            path,
            identity,
            deadline,
        })
    }

    fn query(&self, args: &[&str]) -> Result<(i32, String), Refusal> {
        let (code, bytes) = self.bytes(args, 16384)?;
        Ok((
            code,
            String::from_utf8(bytes).map_err(|_| Refusal::Unsupported)?,
        ))
    }

    fn configure(&self, command: &mut Command) {
        command
            .env_clear()
            .env("LANG", "C")
            .env("GIT_CONFIG_NOSYSTEM", "1")
            .env("GIT_CONFIG_GLOBAL", "/dev/null")
            .env("GIT_TERMINAL_PROMPT", "0")
            .env("GIT_ALLOW_PROTOCOL", "")
            .env("GIT_ALLOC_LIMIT", "64m")
            .current_dir(project::descriptor(&self.root))
            .args([
                "--no-pager",
                "--no-optional-locks",
                "--no-lazy-fetch",
                "--no-replace-objects",
                "--git-dir=.git",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.hooksPath=/dev/null",
            ])
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
    }

    // Only in a new, private staging directory. Both clone and project-init
    // use an explicit object format, no templates and no inherited Git config.
    fn initialize(&self, stage: &File, short: &str, format: &str) -> Result<(), Refusal> {
        let mut command = Command::new("/usr/bin/git");
        self.configure(&mut command);
        command
            .current_dir(project::descriptor(stage))
            .args([
                "init",
                "--quiet",
                "--template=",
                &format!("--initial-branch={short}"),
                &format!("--object-format={format}"),
            ])
            .stdout(Stdio::null());
        guard::confine(&mut command, self.deadline)?;
        let status = command.status().map_err(|_| Refusal::Unsupported)?;
        if !status.success() {
            return Err(Refusal::Denied);
        }
        Ok(())
    }

    fn bytes(&self, args: &[&str], limit: usize) -> Result<(i32, Vec<u8>), Refusal> {
        let remaining = self
            .deadline
            .checked_duration_since(Instant::now())
            .ok_or(Refusal::Offline)?;
        let mut command = Command::new("/usr/bin/timeout");
        command.args([
            "--signal=KILL",
            &format!("{:.3}", remaining.as_secs_f64().max(0.001)),
            "/usr/bin/git",
        ]);
        self.configure(&mut command);
        let mut child = command
            .args(args)
            .spawn()
            .map_err(|_| Refusal::Unsupported)?;
        let mut output = Vec::new();
        let read = child
            .stdout
            .take()
            .unwrap()
            .take(limit as u64 + 1)
            .read_to_end(&mut output);
        let status = child.wait().map_err(|_| Refusal::Offline)?;
        read.map_err(|_| Refusal::Offline)?;
        if output.len() > limit {
            return Err(Refusal::Exhausted);
        }
        match status.code() {
            Some(126 | 127) => Err(Refusal::Unsupported),
            Some(124) | None => Err(Refusal::Offline),
            Some(code) => Ok((code, output)),
        }
    }

    fn line(&self, args: &[&str]) -> Result<Option<String>, Refusal> {
        let (code, mut out) = self.query(args)?;
        if code == 1 && out.is_empty() {
            return Ok(None);
        }
        if code != 0
            || out.pop() != Some('\n')
            || out.is_empty()
            || out.chars().any(char::is_control)
        {
            return Err(Refusal::Invalid);
        }
        Ok(Some(out))
    }

    fn observe(&self) -> Result<Option<Checkout>, Refusal> {
        project::pin_directory(self.path, self.identity)?;
        let Some((worktree, common)) = layout(self.path)? else {
            return Ok(None);
        };
        let (code, meta) = self.query(&[
            "rev-parse",
            "--path-format=absolute",
            "--show-toplevel",
            "--absolute-git-dir",
            "--git-common-dir",
            "--show-object-format",
            "--is-inside-work-tree",
        ])?;
        let mut lines = meta.lines();
        if code != 0
            || lines.next() != Some(self.path)
            || lines.next() != Some(&worktree.path)
            || lines.next() != Some(&common.path)
        {
            return Err(Refusal::Invalid);
        }
        let format = lines.next().ok_or(Refusal::Invalid)?;
        let width = match format {
            "sha1" => 40,
            "sha256" => 64,
            _ => return Err(Refusal::Unsupported),
        };
        if lines.next() != Some("true") || lines.next().is_some() {
            return Err(Refusal::Invalid);
        }
        let branch = self.line(&["symbolic-ref", "--quiet", "--no-recurse", "HEAD"])?;
        if branch
            .as_ref()
            .is_some_and(|s| !s.starts_with("refs/heads/") || s.len() > 4096)
        {
            return Err(Refusal::Unsupported);
        }
        let commit = self.line(&["rev-parse", "--verify", "--quiet", "HEAD^{commit}"])?;
        if let Some(oid) = &commit {
            if oid.len() != width || !oid.bytes().all(|b| b.is_ascii_hexdigit()) {
                return Err(Refusal::Invalid);
            }
        } else {
            // An unreadable object or broken ref is not an empty branch.
            let name = branch.as_deref().ok_or(Refusal::Invalid)?;
            let (status, _) = self.query(&["show-ref", "--exists", name])?;
            if status != 2 {
                return Err(Refusal::Invalid);
            }
        }
        Ok(Some(Checkout {
            worktree,
            common,
            object_format: format.into(),
            branch,
            commit,
        }))
    }
}

fn inspect_directory(path: &str, identity: DirectoryIdentity) -> Result<Option<Checkout>, Refusal> {
    let git = Git::open(path, identity, Instant::now() + Duration::from_secs(5))?;
    let checkout = git.observe()?;
    if checkout != git.observe()? {
        return Err(Refusal::Stale);
    }
    project::pin_directory(path, identity)?;
    Ok(checkout)
}

fn inspect(project: &Project) -> Result<Option<Checkout>, Refusal> {
    inspect_directory(&project.root, project.identity)
}

pub(super) fn recovery_pin(
    path: &str,
    identity: DirectoryIdentity,
) -> Result<Option<String>, Refusal> {
    inspect_directory(path, identity)?
        .map(|checkout| project::files::hash(("gentrix.v1.recovery.checkout", checkout)))
        .transpose()
}

pub(super) fn show(client: &mut Client, id: &str) -> io::Result<()> {
    let project = projects::resolve(client, id.parse().map_err(io::Error::other)?)?;
    let checkout = match inspect(&project) {
        Ok(snapshot) => snapshot,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if projects::resolve(client, project.id)? != project {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    #[derive(Serialize)]
    struct Report {
        project: Project,
        checkout: Option<Checkout>,
        pin: Option<String>,
    }
    let pin = checkout.as_ref().map(|c| c.pin(&project));
    print_private(&Report {
        project,
        checkout,
        pin,
    })
}
