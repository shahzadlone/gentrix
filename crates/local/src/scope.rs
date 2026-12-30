//! A user scope runs the caller's verifier, never the requested workload
//! directly. A successful manager call is not evidence of kernel controls.
use crate::memory::{GroupId, Scan};
use gentrix_protocol::*;
use std::{env, io, process::Command};

const MIB: u64 = 1 << 20;

pub fn budget(high: &str, max: &str, swap: &str) -> io::Result<MemoryBudget> {
    let bytes = |text: &str| {
        text.parse::<u64>()
            .ok()
            .filter(|n| n.to_string() == text)
            .and_then(|n| n.checked_mul(MIB))
            .filter(|&n| n <= i64::MAX as u64)
            .map(Revision)
            .ok_or_else(|| io::Error::other("Expected a whole MiB count within the Linux limit"))
    };
    let budget = MemoryBudget {
        high: bytes(high)?,
        max: bytes(max)?,
        swap: bytes(swap)?,
    };
    budget
        .validate()
        .map_err(|_| io::Error::other("Expected 0 < HIGH_MIB < MAX_MIB"))?;
    Ok(budget)
}

fn scope(unit: &str, description: &str) -> Command {
    let mut command = Command::new("/usr/bin/systemd-run");
    command
        .args([
            "--user",
            "--scope",
            "--quiet",
            "--collect",
            "--expand-environment=no",
            "--slice=gentrix.slice",
        ])
        .arg(format!("--unit={unit}"))
        .arg(format!("--description={description}"))
        .arg("--property=OOMPolicy=kill")
        // Never accept an inherited invocation as this newly allocated unit.
        .env_remove("INVOCATION_ID");
    command
}

pub fn supervisor(unit: &str, run: RunId) -> io::Result<Command> {
    let mut command = scope(unit, &format!("Gentrix terminal owner {run}"));
    command.arg("--").arg(env::current_exe()?);
    Ok(command)
}

pub fn command(unit: &str, description: &str, budget: MemoryBudget) -> io::Result<Command> {
    budget.validate().map_err(|_| io::ErrorKind::InvalidInput)?;
    let mut command = scope(unit, description);
    command
        .arg(format!("--property=MemoryHigh={}", budget.high.0))
        .arg(format!("--property=MemoryMax={}", budget.max.0))
        .arg(format!("--property=MemorySwapMax={}", budget.swap.0))
        .arg("--")
        .arg(env::current_exe()?);
    Ok(command)
}

pub fn verify(unit: &str, budget: MemoryBudget, protected: &[GroupId]) -> io::Result<GroupId> {
    budget.validate().map_err(|_| io::ErrorKind::InvalidInput)?;
    let mut scan = Scan::default();
    let levels = scan.own_unit(unit).ok_or_else(|| {
        io::Error::other("no exclusive placement with group OOM handling in the requested scope")
    })?;
    if levels.len() < 2 || protected.iter().any(|id| levels.contains(id)) {
        return Err(io::Error::other(
            "scope shares a task or keeper failure boundary",
        ));
    }
    // The last visible level is the root, which has no memory controller
    // files. Higher limits apply to siblings' combined charges.
    for (index, level) in levels[..levels.len() - 1].iter().enumerate() {
        verify_level(budget, &scan.groups[level], index == 0)?;
    }
    Ok(levels[0])
}

fn verify_level(budget: MemoryBudget, group: &MemoryGroup, leaf: bool) -> io::Result<()> {
    for (name, observed, Revision(required)) in [
        ("memory.high", group.high, budget.high),
        ("memory.max", group.max, budget.max),
        ("memory.swap.max", group.swap_max, budget.swap),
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
                "{source} {name} is {actual}; requested {required} bytes"
            )));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unknown_tighter_or_unenforced_limits_cannot_release_the_workload() {
        let budget = budget("80", "96", "0").unwrap();
        let bytes = |n| Some(MemoryLimit::Bytes(Revision(n * MIB)));
        let mut level = MemoryGroup {
            device: Revision(1),
            inode: Revision(2),
            current_bytes: None,
            high: bytes(80),
            max: bytes(96),
            swap_current_bytes: None,
            swap_max: bytes(0),
            stalls: MemoryStalls {
                some: None,
                full: None,
            },
            high_events: None,
            oom_events: None,
            oom_kills: None,
        };
        verify_level(budget, &level, true).unwrap();
        level.swap_max = None;
        assert!(verify_level(budget, &level, true).is_err());
        assert!(verify_level(budget, &level, false).is_err());
        level.swap_max = Some(MemoryLimit::Max);
        assert!(verify_level(budget, &level, true).is_err());
        verify_level(budget, &level, false).unwrap();
        level.max = bytes(95);
        assert!(verify_level(budget, &level, false).is_err());
        level.max = bytes(100);
        level.high = bytes(79);
        assert!(verify_level(budget, &level, false).is_err());
        level.high = Some(MemoryLimit::Max);
        verify_level(budget, &level, false).unwrap();
        assert!(verify_level(budget, &level, true).is_err());
    }
}
