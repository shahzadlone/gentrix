//! Best-effort observations on the requesting connection, never stop evidence.
use crate::{desk::clock, job::Job};
use gentrix_protocol::{
    ProcessInfo, ProcessTree, ProcessUsage, Refusal, ResourceSample, Revision, valid_title,
};
use std::{
    fs::{self, File},
    io::Read,
    os::fd::AsRawFd,
    path::{Path, PathBuf},
};

// Count attempts, not successes: disappearing children still cost work. Depth
// also bounds the number of ancestor directories held open during the walk.
const MAX_PROCESSES: usize = 128;
const MAX_THREADS: usize = 512;
const MAX_DEPTH: usize = 32;

fn unit(name: libc::c_int) -> Result<u32, Refusal> {
    // SAFETY: sysconf takes a numeric selector and no pointers.
    u32::try_from(unsafe { libc::sysconf(name) })
        .ok()
        .filter(|&n| n > 0)
        .ok_or(Refusal::Offline)
}

pub(super) fn observe(job: &Job, resources: bool) -> Result<ProcessTree, Refusal> {
    let start = resources.then(clock).transpose()?;
    let before = job.status()?;
    let mut scan = Scan {
        resources,
        ..Scan::default()
    };
    let parent = job
        .managed()
        .map_or_else(std::process::id, |managed| managed.owner_pid);
    if before.exit.is_none() && scan.visit(before.pid, parent, 0).is_none() {
        scan.incomplete = true;
    }

    // Only the owner reaps the leader and records its exit before answering
    // another status request. Never publish a walk across that boundary.
    let status = job.status()?;
    if status.exit.is_some() {
        scan.processes.clear();
        scan.incomplete |= before.exit.is_none() || !status.eof;
    } else {
        scan.incomplete |= before.foreground != status.foreground
            || status
                .foreground
                .is_some_and(|group| !scan.processes.iter().any(|p| p.group == group));
    }
    let sample = match start {
        Some(start_ms) => Some(ResourceSample {
            start_ms,
            end_ms: clock()?,
            ticks_per_second: unit(libc::_SC_CLK_TCK)?,
            page_bytes: unit(libc::_SC_PAGESIZE)?,
        }),
        None => None,
    };
    Ok(ProcessTree {
        status,
        sample,
        processes: scan.processes,
        incomplete: scan.incomplete,
    })
}

#[derive(Default)]
struct Scan {
    processes: Vec<ProcessInfo>,
    resources: bool,
    attempts: usize,
    threads: usize,
    incomplete: bool,
}

impl Scan {
    fn visit(&mut self, pid: u32, parent: u32, depth: usize) -> Option<()> {
        self.attempts += 1;
        if self.processes.iter().any(|p| p.pid == pid) {
            return None;
        }
        // A proc directory descriptor refers to one kernel PID object even
        // after its number is recycled. Keep every ancestor pinned until its
        // children have been checked, including across same-tick PID reuse.
        let handle = File::open(format!("/proc/{pid}")).ok()?;
        let dir = PathBuf::from(format!("/proc/self/fd/{}", handle.as_raw_fd()));
        let first = stat(&dir, self.resources)?;
        if first.parent != parent {
            return None;
        }
        let name = executable(&dir);
        self.incomplete |= name.is_none() || (self.resources && first.usage.is_none());
        let index = self.processes.len();
        self.processes.push(ProcessInfo {
            pid,
            parent,
            group: first.group,
            session: first.session,
            started_ticks: first.started_ticks,
            executable: name,
            state: first.state.to_string(),
            usage: first.usage,
        });
        if self.children(&dir, pid, depth).is_none() {
            self.incomplete = true;
        }
        // A stale parent number could have matched a new, unrelated family.
        // Drop that entire branch if the original parent disappeared or moved.
        let Some(last) = stat(&dir, false) else {
            self.processes.truncate(index);
            return None;
        };
        if last.parent != parent || last.started_ticks != first.started_ticks {
            self.processes.truncate(index);
            return None;
        }
        self.incomplete |= last.group != first.group || last.session != first.session;
        if self.resources && self.processes[index].executable != executable(&dir) {
            self.processes[index].executable = None;
            self.incomplete = true;
        }
        Some(())
    }

    fn children(&mut self, dir: &Path, parent: u32, depth: usize) -> Option<()> {
        let mut ids = String::new();
        for task in fs::read_dir(dir.join("task")).ok()? {
            if self.threads == MAX_THREADS {
                return None;
            }
            self.threads += 1;
            ids.clear();
            // Linux emits decimal PIDs followed by spaces. Even at ten digits
            // per PID this covers more than the remaining process budget.
            let result = task
                .and_then(|entry| File::open(entry.path().join("children")))
                .and_then(|file| {
                    file.take(11 * MAX_PROCESSES as u64)
                        .read_to_string(&mut ids)
                });
            if result.is_err() {
                self.incomplete = true;
                continue;
            }
            for id in ids.split_ascii_whitespace() {
                if self.attempts == MAX_PROCESSES || depth == MAX_DEPTH {
                    return None;
                }
                if self.visit(id.parse().ok()?, parent, depth + 1).is_none() {
                    self.incomplete = true;
                }
            }
        }
        Some(())
    }
}

struct Stat {
    state: char,
    parent: u32,
    group: i32,
    session: i32,
    started_ticks: Revision,
    usage: Option<ProcessUsage>,
}

fn stat(dir: &Path, resources: bool) -> Option<Stat> {
    let bytes = fs::read(dir.join("stat")).ok()?;
    // Field 2 (comm) can contain whitespace, ')' and non-UTF-8 bytes.
    let end = bytes.iter().rposition(|&b| b == b')')?;
    let mut fields = std::str::from_utf8(&bytes[end + 1..])
        .ok()?
        .split_ascii_whitespace();
    let state = fields.next()?.parse().ok()?;
    let parent = fields.next()?.parse().ok()?;
    let group = fields.next()?.parse().ok()?;
    let session = fields.next()?.parse().ok()?;
    let user = fields.nth(7)?; // 14: utime
    let system = fields.next()?; // 15: stime, excluding waited-for children
    let started_ticks = Revision(fields.nth(6)?.parse().ok()?); // 22
    let usage = if resources {
        // A missing counter must not discard otherwise usable ancestry.
        fields.nth(1).and_then(|rss| {
            Some(ProcessUsage {
                user_ticks: Revision(user.parse().ok()?),
                system_ticks: Revision(system.parse().ok()?),
                resident_pages: Revision(rss.parse().ok()?), // 24: approximate RSS
            })
        })
    } else {
        None
    };
    Some(Stat {
        state,
        parent,
        group,
        session,
        started_ticks,
        usage,
    })
}

fn executable(dir: &Path) -> Option<String> {
    let path = fs::read_link(dir.join("exe")).ok()?;
    let name = path.file_name()?.to_str()?;
    if name.len() > 255 || name.ends_with(" (deleted)") || !valid_title(name) {
        return None;
    }
    Some(name.to_owned())
}
