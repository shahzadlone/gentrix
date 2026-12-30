use crate::{Keeper, desk::clock, job::Job};
use gentrix_local::memory::Scan;
use gentrix_protocol::*;

pub(super) fn observe(keeper: &Keeper, job: Option<&Job>) -> Result<MemorySample, Refusal> {
    let start_ms = clock()?;
    let before = job.map(Job::status).transpose()?;
    let mut scan = Scan::default();
    let host = scan.machine();
    let mut scope = match before {
        Some(status) if status.exit.is_some() => None,
        Some(status) => scan.scope(status.pid),
        None => scan.scope(std::process::id()),
    };
    let builds = keeper
        .pressure
        .build_levels(job.map(|job| job.target.run), &mut scan)
        .into_iter()
        .map(|(origin, levels)| BuildMemory {
            origin,
            groups: levels.map(|ids| ids.iter().map(|id| scan.groups[id]).collect()),
        })
        .collect();
    // Only the job owner reaps the leader. Discard observations spanning a
    // reap, even if a successor now occupies the same PID and cgroup.
    let leader_exited = job
        .map(|job| job.status().map(|s| s.exit.is_some()))
        .transpose()?;
    if leader_exited == Some(true) {
        scope = None;
    }
    Ok(MemorySample {
        instance: keeper.instance,
        managed: job.and_then(Job::managed),
        builds: Some(builds),
        target: job.map(|j| j.target),
        leader_exited,
        start_ms,
        end_ms: clock()?,
        host,
        scope,
    })
}
