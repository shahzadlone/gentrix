//! Transfer only the closure of the reviewed object. The receiving Git has
//! its own empty object store and never sees the source path or its config.
use super::super::{Checkout, Git, guard};
use gentrix_local::project;
use gentrix_protocol::{Project, Refusal};
use std::{
    fs::File,
    io::{self, BufRead, BufReader, Read, Write},
    os::fd::AsRawFd,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

const MAX_BLOB_BYTES: u64 = 256 << 20;
const MAX_ENTRIES: usize = 100_000;

// In particular, don't strand a producer if its consumer fails to start,
// rejects the stream, or leaves the pipe full at the deadline.
struct Running {
    child: Child,
    deadline: Instant,
}

impl Drop for Running {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Running {
    fn start(command: &mut Command, deadline: Instant) -> Result<Self, Refusal> {
        guard::confine(command, deadline)?;
        let child = command.spawn().map_err(|_| Refusal::Unsupported)?;
        Ok(Self { child, deadline })
    }

    fn finish(mut self) -> Result<(), Refusal> {
        loop {
            let left = self
                .deadline
                .checked_duration_since(Instant::now())
                .ok_or(Refusal::Offline)?;
            if let Some(status) = self.child.try_wait().map_err(|_| Refusal::Offline)? {
                return if status.success() {
                    Ok(())
                } else {
                    Err(Refusal::Denied)
                };
            }
            std::thread::sleep(left.min(Duration::from_millis(2)));
        }
    }
}

// The guard's child alarm rounds up to whole seconds. Also enforce the
// shared wall deadline while reading metadata from a potentially stalled Git.
impl Read for Running {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        let stdout = self.child.stdout.as_mut().unwrap();
        let mut fd = libc::pollfd {
            fd: stdout.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        let left = self.deadline.saturating_duration_since(Instant::now());
        let timeout = left.as_millis().min(i32::MAX as u128) as i32;
        // SAFETY: fd describes a live, exclusively read pipe and poll gets
        // exactly one writable pollfd. A hangup is readable EOF.
        match unsafe { libc::poll(&mut fd, 1, timeout) } {
            -1 => Err(io::Error::last_os_error()),
            0 => Err(io::ErrorKind::TimedOut.into()),
            _ => stdout.read(buf),
        }
    }
}

fn field(reader: &mut impl BufRead, buf: &mut Vec<u8>) -> Result<bool, Refusal> {
    buf.clear();
    reader
        .take(8192)
        .read_until(0, buf)
        .map_err(|_| Refusal::Offline)?;
    match buf.pop() {
        None => Ok(false),
        Some(0) => Ok(true),
        _ => Err(Refusal::Exhausted),
    }
}

// Count occurrences, not distinct objects: even a tiny pack can repeat the
// same blob or whole subtree many times. Include empty files and directories.
fn tree_size(list: Running) -> Result<bool, Refusal> {
    let mut reader = BufReader::new(list);
    let mut row = Vec::new();
    let mut entries = 0;
    let mut remaining = MAX_BLOB_BYTES;
    let mut attributes = false;
    while field(&mut reader, &mut row)? {
        entries += 1;
        if entries > MAX_ENTRIES {
            return Err(Refusal::Exhausted);
        }
        let tab = row
            .iter()
            .position(|&b| b == b'\t')
            .ok_or(Refusal::Invalid)?;
        let name = &row[tab + 1..];
        if name.len() >= 4096 || name.split(|&b| b == b'/').count() > 128 {
            return Err(Refusal::Exhausted);
        }
        attributes |= name == b".gitattributes" || name.ends_with(b"/.gitattributes");
        let size = std::str::from_utf8(&row[..tab])
            .map_err(|_| Refusal::Invalid)?
            .split_ascii_whitespace()
            .next_back()
            .ok_or(Refusal::Invalid)?;
        if size != "-" {
            let bytes = size.parse::<u64>().map_err(|_| Refusal::Invalid)?;
            remaining = remaining.checked_sub(bytes).ok_or(Refusal::Exhausted)?;
        }
    }
    reader.into_inner().finish()?;
    Ok(attributes)
}

// No filter drivers exist in the fresh repo. Reject transcoding and keyword
// expansion; even forced CRLF conversion can then at most double the total.
fn conversions(names: Running, attrs: Running) -> Result<(), Refusal> {
    let mut reader = BufReader::new(attrs);
    let mut buf = Vec::new();
    while field(&mut reader, &mut buf)? {
        if !field(&mut reader, &mut buf)? || !field(&mut reader, &mut buf)? {
            return Err(Refusal::Invalid);
        }
        if buf != b"unspecified" && buf != b"unset" {
            return Err(Refusal::Unsupported);
        }
    }
    reader.into_inner().finish()?;
    names.finish()
}

pub(super) fn transfer(
    source: &Project,
    snapshot: &Checkout,
    destination: &File,
    deadline: Instant,
) -> Result<(), Refusal> {
    let git = Git::open(&source.root, source.identity, deadline)?;
    let branch = snapshot.branch.as_deref().ok_or(Refusal::Unsupported)?;
    let short = branch.strip_prefix("refs/heads/").ok_or(Refusal::Invalid)?;
    let commit = snapshot.commit.as_deref().ok_or(Refusal::Unsupported)?;
    let command = || {
        let mut cmd = Command::new("/usr/bin/git");
        git.configure(&mut cmd);
        cmd.env("GIT_ATTR_NOSYSTEM", "1")
            .args([
                "-c",
                "core.attributesFile=/dev/null",
                "-c",
                "core.commitGraph=false",
                "-c",
                "core.preloadIndex=false",
                "-c",
                "index.threads=1",
                "-c",
                "checkout.workers=1",
            ])
            .stdout(Stdio::null());
        cmd
    };
    let target = |args: &[&str]| {
        let mut cmd = command();
        cmd.current_dir(project::descriptor(destination)).args(args);
        cmd
    };
    let run = |args: &[&str]| Running::start(&mut target(args), deadline)?.finish();
    run(&[
        "init",
        "--quiet",
        "--template=",
        &format!("--initial-branch={short}"),
        &format!("--object-format={}", snapshot.object_format),
    ])?;

    let mut producer = Running::start(
        command()
            .env("GIT_GRAFT_FILE", "/dev/null")
            .args([
                "pack-objects",
                "--revs",
                "--stdout",
                "--threads=1",
                "--no-use-bitmap-index",
            ])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped()),
        deadline,
    )?;
    // One full hex object ID fits in an empty pipe. Drop stdin to signal EOF.
    writeln!(producer.child.stdin.take().unwrap(), "{commit}").map_err(|_| Refusal::Denied)?;
    let pack = producer.child.stdout.take().unwrap();
    Running::start(
        target(&[
            "index-pack",
            "--stdin",
            "--threads=1",
            "--strict",
            "--max-input-size=268435456",
        ])
        .stdin(pack),
        deadline,
    )?
    .finish()?;
    producer.finish()?;

    let list = Running::start(
        target(&["ls-tree", "-rtlz", commit]).stdout(Stdio::piped()),
        deadline,
    )?;
    if tree_size(list)? {
        let mut names = Running::start(
            target(&["ls-tree", "-rz", "--name-only", commit]).stdout(Stdio::piped()),
            deadline,
        )?;
        let attrs = Running::start(
            target(&[
                "check-attr",
                &format!("--source={commit}"),
                "--stdin",
                "-z",
                "working-tree-encoding",
                "ident",
            ])
            .stdin(names.child.stdout.take().unwrap())
            .stdout(Stdio::piped()),
            deadline,
        )?;
        conversions(names, attrs)?;
    }
    run(&["update-ref", branch, commit])?;
    run(&["read-tree", "--reset", "-u", commit])
}
