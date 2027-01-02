//! Only the pinned rc8 CLI reads its own client identity. No command, path,
//! network destination or environment is supplied by a wire client.
use gentrix_local::Channel;
use gentrix_protocol::GentsIssue::{self, *};
use serde::de::DeserializeOwned;
use sha2::{Digest, Sha256};
use std::{
    env,
    fs::{self, File, Metadata, OpenOptions},
    io::{self, Read},
    os::{
        fd::{AsFd, AsRawFd, FromRawFd},
        unix::{
            fs::{MetadataExt, OpenOptionsExt},
            process::CommandExt,
        },
    },
    path::PathBuf,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

const CLI_SHA: &str = "edc72d85f5a1bb1923fc0eca09077a1d9fd92b491e5e42ecb445546c0d882f72";
const ENDPOINT: &str = "http://127.0.0.1:9191/api/v0/graphql";
const MAX_REPLY: usize = 2 << 20;

#[derive(Clone, Copy, PartialEq, Eq, serde::Serialize)]
pub(super) struct Build(u64, u64, i64, i64);
impl Build {
    fn open() -> Result<(File, Self), GentsIssue> {
        let cli = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(configured("GENTRIX_GENTS_RC8")?)
            .map_err(|_| UnsupportedBuild)?;
        let build = Self::read(&cli)?;
        Ok((cli, build))
    }

    fn read(file: &File) -> Result<Self, GentsIssue> {
        let m = file.metadata().map_err(|_| UnsupportedBuild)?;
        // SAFETY: geteuid takes no arguments and cannot fail.
        if !m.is_file()
            || m.len() != 316_412_592
            || m.mode() & 0o6022 != 0
            || (m.uid() != 0 && m.uid() != unsafe { libc::geteuid() })
        {
            return Err(UnsupportedBuild);
        }
        Ok(Self(m.dev(), m.ino(), m.ctime(), m.ctime_nsec()))
    }
}

pub(super) struct Reader<'a> {
    client: &'a Channel,
    cli: File,
    build: Build,
    runtime: PathBuf,
    home: PathBuf,
    root: (u64, u64),
    deadline: Instant,
    pub installation: String,
}

fn configured(name: &str) -> Result<PathBuf, GentsIssue> {
    env::var_os(name)
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .ok_or(NotConfigured)
}

impl<'a> Reader<'a> {
    pub fn open(client: &'a Channel, cache: &mut Option<Build>) -> Result<Self, GentsIssue> {
        let deadline = Instant::now() + Duration::from_secs(6);
        let (mut cli, build) = Build::open()?;
        let runtime = configured("GENTRIX_GENTS_HOME")?;
        let home = configured("HOME")?;
        if cache.as_ref() != Some(&build) {
            let mut hash = Sha256::new();
            io::copy(&mut cli, &mut hash).map_err(|_| UnsupportedBuild)?;
            if format!("{:x}", hash.finalize()) != CLI_SHA || Build::read(&cli)? != build {
                return Err(UnsupportedBuild);
            }
            *cache = Some(build);
        }
        let meta = private(&runtime)?;
        let mut hash = Sha256::new();
        hash.update(b"gentrix.gents.rc8\0");
        hash.update(runtime.as_os_str().as_encoded_bytes());
        hash.update([0]);
        hash.update(home.as_os_str().as_encoded_bytes());
        hash.update([0]);
        hash.update(
            env::var_os("XDG_DATA_HOME")
                .unwrap_or_default()
                .as_encoded_bytes(),
        );
        hash.update(meta.dev().to_be_bytes());
        hash.update(meta.ino().to_be_bytes());
        let installation = format!("{:x}", hash.finalize());
        Ok(Self {
            client,
            cli,
            build,
            runtime,
            home,
            root: (meta.dev(), meta.ino()),
            deadline,
            installation,
        })
    }

    pub(super) fn adapter(self) -> Result<gentrix_protocol::GentsAdapter, GentsIssue> {
        // Probe the descriptor whose build we actually verified. A mode-bit
        // check would miss noexec mounts; an unavailable probe isn't denial.
        // SAFETY: the open descriptor and empty C string live through the call.
        let access = unsafe {
            libc::syscall(
                libc::SYS_faccessat2,
                self.cli.as_raw_fd(),
                c"".as_ptr(),
                libc::X_OK,
                libc::AT_EMPTY_PATH | libc::AT_EACCESS,
            )
        };
        let execute_access = if access == 0 {
            Some(true)
        } else {
            match io::Error::last_os_error().raw_os_error() {
                Some(libc::EACCES) => Some(false),
                _ => None,
            }
        };
        let executable = fs::read_link(gentrix_local::project::descriptor(&self.cli))
            .ok()
            .and_then(|p| p.into_os_string().into_string().ok());
        self.recheck()?;
        Ok(gentrix_protocol::GentsAdapter {
            build: "Gents 1.0.0-rc8 · Linux x86-64".into(),
            sha256: CLI_SHA.into(),
            installation: self.installation,
            executable,
            execute_access,
            queue_edits_enabled: super::reorder::enabled(),
            observed_unix_ms: super::activity::observed_now()?,
        })
    }

    pub(super) fn continuation(
        self,
        session: gentrix_protocol::GentsSession,
        readiness: String,
    ) -> Result<gentrix_protocol::GentsContinuation, GentsIssue> {
        use gentrix_local::project::files::{display_control, hash};
        // Queries run by descriptor. A manual command instead names paths:
        // both names must still lead to exactly the reviewed objects.
        let home = fs::canonicalize(&self.runtime).map_err(|_| HomeUnavailable)?;
        if home != self.runtime {
            return Err(HomeUnavailable);
        }
        let home = home
            .into_os_string()
            .into_string()
            .map_err(|_| HomeUnavailable)?;
        if home.chars().any(display_control) {
            return Err(HomeUnavailable);
        }
        let binary_id = hash(("gentrix.gents.continuation.binary.v1", self.build))
            .map_err(|_| InvalidResponse)?;
        let (current, build) = Build::open()?;
        if build != self.build {
            return Err(IdentityChanged);
        }
        let adapter = self.adapter()?;
        let path = adapter.executable.as_deref().ok_or(UnsupportedBuild)?;
        if adapter.execute_access != Some(true)
            || path.chars().any(display_control)
            || fs::canonicalize(path)
                .map_err(|_| UnsupportedBuild)?
                .to_str()
                != Some(path)
            || Build::read(&current)? != build
        {
            return Err(UnsupportedBuild);
        }
        Ok(gentrix_protocol::GentsContinuation {
            adapter,
            binary_id,
            home,
            session,
            readiness,
        })
    }

    pub fn recheck(&self) -> Result<(), GentsIssue> {
        if Build::read(&self.cli)? != self.build {
            return Err(UnsupportedBuild);
        }
        let m = private(&self.runtime)?;
        if self.root != (m.dev(), m.ino()) {
            return Err(IdentityChanged);
        }
        Ok(())
    }

    pub fn query<T: DeserializeOwned>(
        &self,
        args: &[&str],
        failed: GentsIssue,
    ) -> Result<T, GentsIssue> {
        self.invoke(args, failed, Some(self.client))
    }

    // Only the reservation owner may call this. Once started, the issuer
    // can apply a signed replacement even if the original window closes.
    pub(super) fn reorder<T: DeserializeOwned>(
        &self,
        queue: &gentrix_protocol::GentsQueue,
        order: &[&str],
    ) -> Result<T, GentsIssue> {
        let mut args = vec![
            "utils",
            "debug",
            "request",
            "reorder-pending",
            "--node-did",
            &queue.scope.node_did,
            "--session-id",
            &queue.scope.session_id,
        ];
        args.reserve(2 * (queue.entries.len() + order.len()));
        for entry in &queue.entries {
            args.extend(["--expected-request-doc-id", entry.document_id.as_str()]);
        }
        for &doc in order {
            args.extend(["--request-doc-id", doc]);
        }
        self.invoke(&args, RequestUnavailable, None)
    }

    fn invoke<T: DeserializeOwned>(
        &self,
        args: &[&str],
        failed: GentsIssue,
        viewer: Option<&Channel>,
    ) -> Result<T, GentsIssue> {
        self.recheck()?;
        if Instant::now() >= self.deadline {
            return Err(TimedOut);
        }
        let mut command = Command::new(gentrix_local::project::descriptor(&self.cli));
        command
            .args(args)
            .arg("--home")
            .arg(&self.runtime)
            .args(["--graphql", ENDPOINT])
            .current_dir("/")
            .env_clear()
            .env("HOME", &self.home)
            .env("PATH", "/usr/bin:/bin")
            .env("LANG", "C.UTF-8")
            .stdin(Stdio::null())
            .stderr(Stdio::null())
            .stdout(Stdio::piped());
        // Both commands are JSON-only; neither takes --output in rc8.
        if !args.starts_with(&["utils", "data", "query", "find"])
            && !args.starts_with(&["utils", "debug", "response", "show"])
        {
            command.args(["--output", "json"]);
        }
        if let Some(data) = env::var_os("XDG_DATA_HOME") {
            command.env("XDG_DATA_HOME", data);
        }
        let parent = std::process::id();
        // SAFETY: async-signal-safe Linux syscalls only, before exec. Prevent
        // inherited sockets and a provider reader outliving its supervisor.
        unsafe {
            command.pre_exec(move || {
                if libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGKILL) < 0
                    || libc::getppid() as u32 != parent
                    || libc::syscall(
                        libc::SYS_close_range,
                        3u32,
                        u32::MAX,
                        libc::CLOSE_RANGE_CLOEXEC,
                    ) < 0
                {
                    return Err(io::ErrorKind::PermissionDenied.into());
                }
                Ok(())
            });
        }
        let mut child = command.spawn().map_err(|_| UnsupportedBuild)?;
        let result = collect(viewer, &mut child, self.deadline, failed);
        if result.is_err() {
            let _ = child.kill();
            let _ = child.wait();
        }
        let bytes = result?;
        serde_json::from_slice(&bytes).map_err(|_| InvalidResponse)
    }
}

fn private(runtime: &std::path::Path) -> Result<Metadata, GentsIssue> {
    let m = fs::symlink_metadata(runtime).map_err(|_| HomeUnavailable)?;
    // SAFETY: geteuid takes no arguments and cannot fail.
    if !m.is_dir() || m.uid() != unsafe { libc::geteuid() } || m.mode() & 0o077 != 0 {
        return Err(HomeUnavailable);
    }
    Ok(m)
}

fn collect(
    viewer: Option<&Channel>,
    child: &mut Child,
    end: Instant,
    failed: GentsIssue,
) -> Result<Vec<u8>, GentsIssue> {
    let mut pipe = child.stdout.take().unwrap();
    // SAFETY: this direct child has not been reaped. On success pidfd_open
    // transfers ownership of a new descriptor to us.
    let fd = unsafe { libc::syscall(libc::SYS_pidfd_open, child.id(), 0u32) } as i32;
    if fd < 0 {
        return Err(failed);
    }
    let exit = unsafe { File::from_raw_fd(fd) };
    let mut bytes = Vec::new();
    let mut buf = [0; 8192];
    // Drain before waiting for exit. Both slow output and a process which
    // closes stdout early are bounded by the same absolute deadline.
    let wait = |fd: &std::os::fd::BorrowedFd<'_>| {
        let result = match viewer {
            Some(client) => client.wait_for_reader(fd, end),
            None => Channel::wait_for_receipt(fd, end),
        };
        result.map_err(|e| {
            if e.kind() == io::ErrorKind::TimedOut {
                TimedOut
            } else {
                failed
            }
        })
    };
    loop {
        wait(&pipe.as_fd())?;
        let n = pipe.read(&mut buf).map_err(|_| failed)?;
        if n == 0 {
            wait(&exit.as_fd())?;
            break;
        } else if bytes.len() + n > MAX_REPLY {
            return Err(Limit);
        } else {
            bytes.extend_from_slice(&buf[..n]);
        }
    }
    if !child.wait().map_err(|_| failed)?.success() {
        return Err(failed);
    }
    Ok(bytes)
}
