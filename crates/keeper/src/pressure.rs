//! One sampler per keeper. Read-side clients only project an immutable cut;
//! neither a busy viewer nor an absent desktop drives the sampling clock.
mod detector;
#[cfg(test)]
mod tests;

use crate::{
    Keeper,
    desk::clock,
    job::Job,
    memory::{GroupId, Levels, Scan},
};
use detector::{Detector, MAX_GAP_MS};
use gentrix_protocol::*;
use std::{
    collections::BTreeMap,
    io,
    sync::{Arc, Mutex},
    thread,
    time::Duration,
};

const PERIOD: Duration = Duration::from_secs(2);

#[derive(Default)]
pub(super) struct Monitor(Mutex<Option<Arc<Cut>>>);

struct Cut {
    start_ms: Revision,
    end_ms: Revision,
    host: PressureZone,
    keeper: Option<Levels>,
    leaders: BTreeMap<RunId, Levels>,
    groups: BTreeMap<GroupId, PressureZone>,
}

impl Monitor {
    pub fn report(&self, instance: Instance, job: Option<&Job>) -> Result<PressureReport, Refusal> {
        let cut = self.0.lock().unwrap().clone().ok_or(Refusal::Busy)?;
        let levels = match job {
            Some(job) => job
                .live_pid()
                .and_then(|_| cut.leaders.get(&job.target.run)),
            None => cut.keeper.as_ref(),
        };
        let groups = levels.map(|ids| {
            ids.iter()
                .map(|id| GroupPressure {
                    device: id.0,
                    inode: id.1,
                    zone: cut.groups[id].clone(),
                })
                .collect()
        });
        Ok(PressureReport {
            instance,
            target: job.map(|job| job.target),
            start_ms: cut.start_ms,
            end_ms: cut.end_ms,
            stale: clock()?.0.saturating_sub(cut.start_ms.0) > MAX_GAP_MS,
            host: cut.host.clone(),
            groups,
        })
    }
}

#[derive(Default)]
struct Sampler {
    host: Detector,
    groups: BTreeMap<GroupId, Detector>,
}

impl Sampler {
    fn collect(&mut self, keeper: &Keeper) -> Result<Cut, Refusal> {
        let start_ms = clock()?;
        let jobs: Vec<_> = {
            let state = keeper.state.lock().unwrap();
            state
                .jobs
                .values()
                .chain(
                    state
                        .temporary
                        .panes()
                        .filter_map(|id| state.temporary.job(id)),
                )
                .cloned()
                .collect()
        };
        let mut scan = Scan::default();
        let host = scan.machine();
        let owner = scan.levels(std::process::id());
        let mut leaders = BTreeMap::new();
        for job in jobs {
            if let Some(pid) = job.live_pid()
                && let Some(levels) = scan.levels(pid)
                && job.live_pid() == Some(pid)
            {
                leaders.insert(job.target.run, levels);
            }
        }
        let end_ms = clock()?;
        // Never infer recovery on a failed membership lookup. Keep at most
        // one pass worth of unresolved groups, keyed by kernel ID, not path.
        let mut missing = 0;
        self.groups.retain(|key, detector| {
            if scan.groups.contains_key(key) {
                return true;
            }
            if missing < crate::memory::MAX_GROUPS && detector.missing() {
                missing += 1;
                return true;
            }
            false
        });
        let groups = scan
            .groups
            .into_iter()
            .map(|(key, sample)| {
                (
                    key,
                    self.groups.entry(key).or_default().group(end_ms.0, sample),
                )
            })
            .collect();
        Ok(Cut {
            start_ms,
            end_ms,
            host: self.host.host(start_ms.0, host),
            keeper: owner,
            leaders,
            groups,
        })
    }
}

pub(super) fn start(keeper: &Arc<Keeper>) -> io::Result<()> {
    let weak = Arc::downgrade(keeper);
    thread::Builder::new()
        .name("memory-sampler".into())
        .spawn(move || {
            let mut sampler = Sampler::default();
            while let Some(keeper) = weak.upgrade() {
                if let Ok(cut) = sampler.collect(&keeper) {
                    let previous = keeper.pressure.0.lock().unwrap().replace(Arc::new(cut));
                    drop(previous);
                }
                drop(keeper);
                thread::sleep(PERIOD);
            }
        })?;
    Ok(())
}
