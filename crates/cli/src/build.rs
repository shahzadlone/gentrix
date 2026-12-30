//! Explicit local build only. The systemd scope starts this verifier, not
//! the requested program. No shell, adoption, retry or uncapped fallback.
use super::*;
use gentrix_local::memory::{GroupId, Scan};
use std::{os::unix::process::CommandExt, process::Command};

const MIB: u64 = 1 << 20;

#[derive(Clone, Copy)]
struct Budget {
    high: u64,
    max: u64,
    swap: u64,
}

impl Budget {
    fn parse(high: &str, max: &str, swap: &str) -> io::Result<Self> {
        let bytes = |s: &str| {
            s.parse::<u64>()
                .ok()
                .filter(|n| n.to_string() == s)
                .and_then(|n| n.checked_mul(MIB))
                .filter(|&n| n <= i64::MAX as u64)
                .ok_or_else(|| {
                    io::Error::other("Expected a whole MiB count within the Linux limit")
                })
        };
        let b = Self {
            high: bytes(high)?,
            max: bytes(max)?,
            swap: bytes(swap)?,
        };
        if b.high == 0 || b.high >= b.max {
            return Err(io::Error::other("Build requires 0 < HIGH_MIB < MAX_MIB"));
        }
        Ok(b)
    }

    fn verify(self, group: &MemoryGroup, leaf: bool) -> io::Result<()> {
        for (name, observed, required) in [
            ("memory.high", group.high, self.high),
            ("memory.max", group.max, self.max),
            ("memory.swap.max", group.swap_max, self.swap),
        ] {
            let accepted = match observed {
                Some(MemoryLimit::Bytes(value)) if leaf => value.0 == required,
                Some(MemoryLimit::Bytes(value)) => value.0 >= required,
                Some(MemoryLimit::Max) => !leaf,
                None => false,
            };
            if !accepted {
                let source = if leaf { "scope" } else { "shared ancestor" };
                let actual = match observed {
                    Some(MemoryLimit::Bytes(v)) => v.0.to_string(),
                    Some(MemoryLimit::Max) => "unlimited".into(),
                    None => "unknown".into(),
                };
                return Err(io::Error::other(format!(
                    "Build refused: {source} {name} is {actual}; requested {required} bytes"
                )));
            }
        }
        Ok(())
    }
}

fn origin(client: &mut Client, task: TaskId) -> io::Result<Target> {
    let location = client.resolve(Selector::Task(task))?;
    if location.task != task || location.ended || location.parked || location.closed.is_some() {
        return Err(io::Error::other("Build requires an open task"));
    }
    let target = location.target;
    let status = client.wait(target, 0)?;
    // A copied GENTRIX_TASK is not proof of origin. Only a child in the
    // original terminal session may leave it for an independent scope.
    // SAFETY: getsid(0) queries this process's own kernel session.
    let sid = unsafe { libc::getsid(0) };
    if sid <= 0
        || sid as u32 != status.pid
        || status.pid == std::process::id()
        || status.target != target
        || status.exit.is_some()
        || status.eof
    {
        return Err(io::Error::other(
            "Build requires a child of the live task's terminal session",
        ));
    }
    Ok(target)
}

fn placement(client: &mut Client, target: Target) -> io::Result<Vec<GroupId>> {
    let mut protected = Vec::with_capacity(2);
    for subject in [None, Some(target)] {
        let sample = resources::read_memory(client, subject)?;
        let leaf = sample
            .scope
            .as_ref()
            .and_then(|s| s.groups.first())
            .ok_or_else(|| {
                io::Error::other("Build refused: cannot verify keeper and task placement")
            })?;
        protected.push((leaf.device, leaf.inode));
    }
    Ok(protected)
}

fn revision(text: &str) -> io::Result<Revision> {
    let number: u64 = text.parse().map_err(|_| invalid())?;
    if number.to_string() != text {
        return Err(invalid());
    }
    Ok(Revision(number))
}

fn policy(client: &mut Client, change: Option<BuildChange>) -> io::Result<BuildGate> {
    let instance = client.instance();
    match client.request(Action::BuildGate { instance, change })? {
        Outcome::BuildGate {
            instance: actual,
            gate,
        } if actual == instance => Ok(gate),
        Outcome::Refused(reason) => Err(io::Error::other(format!("Build gate: {reason:?}"))),
        _ => Err(invalid()),
    }
}

pub(super) fn gate(client: &mut Client, args: &[String]) -> io::Result<()> {
    let change = match args {
        [] => None,
        [verb, prior] if matches!(verb.as_str(), "allow" | "defer") => Some(BuildChange {
            expected: revision(prior)?,
            deferred: verb == "defer",
        }),
        _ => return Err(invalid()),
    };
    let gate = policy(client, change)?;
    println!(
        "{}",
        serde_json::json!({"instance": client.instance(), "builds": gate})
    );
    Ok(())
}

fn admission(client: &mut Client) -> io::Result<Revision> {
    let gate = policy(client, None)?;
    if gate.deferred {
        return Err(io::Error::other(
            "New Gentrix builds are deferred on this keeper. Nothing queued. Inspect gentrix build-gate.",
        ));
    }
    Ok(gate.revision)
}

pub(super) fn run(args: &[String]) -> io::Result<()> {
    let (placed, request) = match args {
        [flag, run, id, prior, rest @ ..] if flag == "--placed" => {
            let run: RunId = run.parse().map_err(io::Error::other)?;
            let build: OperationId = id.parse().map_err(io::Error::other)?;
            (Some((run, build, revision(prior)?)), rest)
        }
        _ => (None, args),
    };
    let [high, max, swap, separator, program, argv @ ..] = request else {
        return Err(invalid());
    };
    if separator != "--" || !program.starts_with('/') {
        return Err(invalid());
    }
    let budget = Budget::parse(high, max, swap)?;
    config::check_host(false)?;
    let task = env::var("GENTRIX_TASK")
        .ok()
        .and_then(|s| s.strip_prefix("task:")?.parse().ok())
        .ok_or_else(|| io::Error::other("Build must run inside a live Gentrix task"))?;
    let mut client = Client::connect()?;
    if !client.supports("run.memory") {
        return Err(io::Error::other(
            "Build refused: keeper cannot verify memory groups",
        ));
    }
    if !client.supports("build.track") || !client.supports("build.gate") {
        return Err(io::Error::other(
            "Build refused: keeper cannot track build admission",
        ));
    }
    let target = origin(&mut client, task)?;
    let (build, prior) = match placed {
        Some((run, build, prior)) if run == target.run => (build, prior),
        Some(_) => return Err(io::Error::other("Build refused: initiating run changed")),
        None => (Client::operation_id()?, admission(&mut client)?),
    };
    let unit = gentrix_local::memory::build_unit(target.run, build);
    if placed.is_none() {
        let verifier = env::current_exe()?;
        let err = Command::new("/usr/bin/systemd-run")
            .args([
                "--user",
                "--scope",
                "--quiet",
                "--collect",
                "--expand-environment=no",
                "--slice=gentrix.slice",
            ])
            .arg(format!("--unit={unit}"))
            .arg(format!("--description=Gentrix build {build}"))
            .arg(format!("--property=MemoryHigh={}", budget.high))
            .arg(format!("--property=MemoryMax={}", budget.max))
            .arg(format!("--property=MemorySwapMax={}", budget.swap))
            .args(["--property=OOMPolicy=kill", "--"])
            .arg(verifier)
            .args(["build", "--placed"])
            .arg(target.run.to_string())
            .arg(build.to_string())
            .arg(prior.0.to_string())
            .args(request)
            .exec();
        return Err(io::Error::other(format!("Build scope unavailable: {err}")));
    }
    let protected = placement(&mut client, target)?;
    let mut scan = Scan::default();
    let levels = scan.own_unit(&unit).ok_or_else(|| {
        io::Error::other("Build refused: no exclusive placement in the requested scope")
    })?;
    if levels.len() < 2 || protected.iter().any(|id| levels.contains(id)) {
        return Err(io::Error::other(
            "Build refused: scope shares a task or keeper failure boundary",
        ));
    }
    // The last visible level is the root, which has no memory controller
    // files. Above the leaf, limits apply to siblings' combined charges.
    for (index, level) in levels[..levels.len() - 1].iter().enumerate() {
        budget.verify(&scan.groups[level], index == 0)?;
    }
    if origin(&mut client, task)? != target {
        return Err(io::Error::other("Build refused: original task changed"));
    }
    // Final admission and registration are one decision. A defer/allow
    // cycle during placement must not release this old request.
    let (device, inode) = levels[0];
    let request = BuildAdmission {
        target,
        pid: std::process::id(),
        expected: prior,
        origin: BuildOrigin {
            run: target.run,
            build,
            device,
            inode,
            requested: BuildBudget {
                high: Revision(budget.high),
                max: Revision(budget.max),
                swap: Revision(budget.swap),
            },
        },
    };
    match client.request(Action::AdmitBuild(request))? {
        Outcome::BuildAdmitted { build: actual } if actual == build => (),
        Outcome::Refused(reason) => {
            return Err(io::Error::other(format!(
                "Build admission refused: {reason:?}. Nothing queued."
            )));
        }
        _ => return Err(invalid()),
    }
    drop(client);
    let (Revision(device), Revision(inode)) = (device, inode);
    eprintln!(
        "Gentrix build {build} · run {} · group {device}:{inode} · verified high/max/swap {high}/{max}/{swap} MiB · shared ancestors still apply",
        target.run
    );
    Err(Command::new(program).args(argv).exec())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unknown_tighter_or_unenforced_limits_cannot_release_the_build() {
        let budget = Budget::parse("80", "96", "0").unwrap();
        let bytes = |n| Some(MemoryLimit::Bytes(Revision(n * MIB)));
        let mut level = MemoryGroup {
            device: Revision(1),
            inode: Revision(2),
            current_bytes: None,
            high: bytes(80),
            max: bytes(96),
            swap_max: bytes(0),
            swap_current_bytes: None,
            stalls: MemoryStalls {
                some: None,
                full: None,
            },
            high_events: None,
            oom_events: None,
            oom_kills: None,
        };
        budget.verify(&level, true).unwrap();
        level.swap_max = None;
        assert!(budget.verify(&level, true).is_err());
        assert!(budget.verify(&level, false).is_err());
        level.swap_max = Some(MemoryLimit::Max);
        assert!(budget.verify(&level, true).is_err());
        budget.verify(&level, false).unwrap();
        level.max = bytes(95);
        assert!(budget.verify(&level, false).is_err());
        level.max = bytes(100);
        level.high = bytes(79);
        assert!(budget.verify(&level, false).is_err());
        level.high = Some(MemoryLimit::Max);
        budget.verify(&level, false).unwrap();
        assert!(budget.verify(&level, true).is_err());
    }
}
