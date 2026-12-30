//! Explicit local build only. The systemd scope starts this verifier, not
//! the requested program. No shell, adoption, retry or uncapped fallback.
use super::*;
use gentrix_local::{memory::GroupId, scope};
use std::{os::unix::process::CommandExt, process::Command};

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
    let mut protected = Vec::with_capacity(3);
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
        if let Some(managed) = sample.managed {
            protected.push((managed.owner_device, managed.owner_inode));
        }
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
    let budget = scope::budget(high, max, swap)?;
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
        let err = scope::command(&unit, &format!("Gentrix build {build}"), budget)?
            .args(["build", "--placed"])
            .arg(target.run.to_string())
            .arg(build.to_string())
            .arg(prior.0.to_string())
            .args(request)
            .exec();
        return Err(io::Error::other(format!("Build scope unavailable: {err}")));
    }
    let protected = placement(&mut client, target)?;
    let (device, inode) = scope::verify(&unit, budget, &protected)
        .map_err(|e| io::Error::other(format!("Build refused: {e}")))?;
    if origin(&mut client, task)? != target {
        return Err(io::Error::other("Build refused: original task changed"));
    }
    // Final admission and registration are one decision. A defer/allow
    // cycle during placement must not release this old request.
    let request = BuildAdmission {
        target,
        pid: std::process::id(),
        expected: prior,
        origin: BuildOrigin {
            run: target.run,
            build,
            device,
            inode,
            requested: budget,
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
