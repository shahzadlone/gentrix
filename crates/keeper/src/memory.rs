use crate::{desk::clock, job::Job};
use gentrix_local::memory::Scan;
use gentrix_protocol::*;

pub(super) fn observe(instance: Instance, job: Option<&Job>) -> Result<MemorySample, Refusal> {
    let start_ms = clock()?;
    let before = job.map(Job::status).transpose()?;
    let mut scan = Scan::default();
    let host = scan.machine();
    let mut scope = match before {
        Some(status) if status.exit.is_some() => None,
        Some(status) => scan.scope(status.pid),
        None => scan.scope(std::process::id()),
    };
    // Only the job owner reaps the leader. Discard observations spanning a
    // reap, even if a successor now occupies the same PID and cgroup.
    let leader_exited = job
        .map(|job| job.status().map(|s| s.exit.is_some()))
        .transpose()?;
    if leader_exited == Some(true) {
        scope = None;
    }
    Ok(MemorySample {
        instance,
        target: job.map(|j| j.target),
        leader_exited,
        start_ms,
        end_ms: clock()?,
        host,
        scope,
    })
}
