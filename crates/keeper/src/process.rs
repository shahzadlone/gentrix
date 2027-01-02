//! Best-effort observations on the requesting connection, never stop evidence.
use crate::{desk::clock, job::Job};
use gentrix_protocol::{
    Action, EvidenceSource, Outcome, ProcessInfo, ProcessTree, ProcessUsage, ProgramEvidence,
    Refusal, ReportedState, ResourceSample, Revision, ScreenCheck, ScreenProgram, ScreenRule,
    valid_title,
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

// No /proc work on the parser thread. Names are eligibility hints, not
// identity: the executable can be renamed and other processes can print.
#[derive(PartialEq, Eq)]
struct Candidate {
    group: i32,
    started: Revision,
    program: ScreenProgram,
}

fn candidate(tree: &ProcessTree) -> Result<Candidate, ScreenCheck> {
    let status = &tree.status;
    let group = status
        .foreground
        .filter(|group| *group > 0)
        .ok_or(ScreenCheck::ForegroundUnknown)?;
    let mut members = tree.processes.iter().filter(|p| p.group == group);
    let member = members.next().ok_or(ScreenCheck::ForegroundUnknown)?;
    if members.next().is_some() {
        return Err(ScreenCheck::Ambiguous);
    }
    if tree.incomplete || member.pid != group as u32 || member.session as u32 != status.pid {
        return Err(ScreenCheck::ForegroundUnknown);
    }
    match member.state.as_str() {
        "T" | "t" => return Err(ScreenCheck::Suspended),
        "S" | "R" | "D" => (),
        _ => return Err(ScreenCheck::ForegroundUnknown),
    }
    let program = match member.executable.as_deref() {
        Some("codex") => ScreenProgram::Codex,
        Some("claude") => ScreenProgram::Claude,
        Some("claude-code") => ScreenProgram::ClaudeCode,
        _ => return Err(ScreenCheck::Unrecognized),
    };
    Ok(Candidate {
        group,
        started: member.started_ticks,
        program,
    })
}

fn sample(job: &Job, screen: bool) -> Result<Box<ProgramEvidence>, Refusal> {
    let action = Action::ProgramEvidence {
        target: job.target,
        screen,
    };
    let Outcome::ProgramEvidence(mut result) = job.request(action, Vec::new())? else {
        return Err(Refusal::Offline);
    };
    if result.target != job.target {
        return Err(Refusal::Stale);
    }
    result.screen.status = match result.source {
        EvidenceSource::Ended => ScreenCheck::Ended,
        EvidenceSource::Reporter | EvidenceSource::Osc => ScreenCheck::Reported,
        _ if matches!(
            result.last_change,
            Some(gentrix_protocol::ReportChange::Prompt | gentrix_protocol::ReportChange::Clear)
        ) =>
        {
            ScreenCheck::Released
        }
        _ if result.foreground.is_none() => ScreenCheck::ForegroundUnknown,
        _ => result.screen.status,
    };
    Ok(result)
}

pub(super) fn screen_hint(job: &Job) -> Result<Outcome, Refusal> {
    let mut initial = sample(job, false)?;
    if initial.screen.status != ScreenCheck::NotRequested {
        return Ok(Outcome::ProgramEvidence(initial));
    }
    let expected = match candidate(&observe(job, false)?) {
        Ok(identity) if Some(identity.group) == initial.foreground => identity,
        other => {
            initial.screen.status = other.err().unwrap_or(ScreenCheck::ForegroundChanged);
            return Ok(Outcome::ProgramEvidence(initial));
        }
    };
    let mut cut = sample(job, true)?;
    if !matches!(
        cut.screen.status,
        ScreenCheck::NoMatch | ScreenCheck::Matched
    ) {
        return Ok(Outcome::ProgramEvidence(cut));
    }
    if Some(expected.group) != cut.foreground
        || candidate(&observe(job, false)?).as_ref() != Ok(&expected)
    {
        // The row may belong to either foreground. Discard even coordinates.
        cut.screen = initial.screen;
        cut.screen.status = ScreenCheck::ForegroundChanged;
    } else {
        cut.screen.program = Some(expected.program);
        if let Some(rule) = cut.screen.rule {
            cut.source = EvidenceSource::Screen;
            cut.state = Some(match rule {
                ScreenRule::Confirmation => ReportedState::Blocked,
                ScreenRule::Interrupt => ReportedState::Working,
            });
        }
    }
    Ok(Outcome::ProgramEvidence(cut))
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
