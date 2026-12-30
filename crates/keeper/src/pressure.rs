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
pub(super) struct Monitor(Mutex<Published>);

#[derive(Default)]
struct Published {
    cut: Option<Arc<Cut>>,
    alerts: Arc<Vec<PressureAlert>>,
    revision: Revision,
    changed: crate::edge::Edge,
}

struct Cut {
    start_ms: Revision,
    end_ms: Revision,
    host: PressureZone,
    keeper: Option<Levels>,
    leaders: BTreeMap<RunId, Levels>,
    groups: BTreeMap<GroupId, PressureZone>,
}

fn alert(episode: &PressureEpisode, group: Option<AlertGroup>) -> PressureAlert {
    PressureAlert {
        group,
        opened_ms: episode.opened_ms,
        critical: episode.critical,
        reasons: episode
            .reasons
            .iter()
            .map(|reason| AlertSignal {
                signal: reason.signal,
                phase: reason.phase,
                since_ms: reason.since_ms,
            })
            .collect(),
    }
}

impl Cut {
    // The cache belongs to the keeper, not a guest. Missing placement
    // cannot establish that a previously affected keeper is safe again.
    fn cache_pressure(&self) -> Option<bool> {
        if self.host.episode.is_some() {
            return Some(true);
        }
        self.keeper
            .as_ref()
            .map(|levels| levels.iter().any(|id| self.groups[id].episode.is_some()))
    }

    fn alerts(&self) -> Vec<PressureAlert> {
        let mut alerts = Vec::new();
        if let Some(episode) = &self.host.episode {
            alerts.push(alert(episode, None));
        }
        for (&id, zone) in &self.groups {
            let Some(episode) = &zone.episode else {
                continue;
            };
            let keeper = self
                .keeper
                .as_ref()
                .is_some_and(|levels| levels.contains(&id));
            let runs: Vec<_> = self
                .leaders
                .iter()
                .filter_map(|(&run, levels)| levels.contains(&id).then_some(run))
                .collect();
            if keeper || !runs.is_empty() {
                alerts.push(alert(
                    episode,
                    Some(AlertGroup {
                        device: id.0,
                        inode: id.1,
                        keeper,
                        runs,
                    }),
                ));
            }
        }
        alerts
    }
}

impl Monitor {
    fn publish(&self, cut: Cut) {
        let alerts = cut.alerts();
        let cut = Arc::new(cut);
        let mut state = self.0.lock().unwrap();
        let previous = state.cut.replace(cut);
        if previous.is_none() || *state.alerts != alerts {
            state.alerts = Arc::new(alerts);
            state.revision.0 += 1;
            state.changed.notify();
        }
        drop(state);
        drop(previous);
    }

    pub fn follow(
        &self,
        instance: Instance,
        after: Option<Revision>,
        channel: &gentrix_local::Channel,
    ) -> Result<Outcome, Refusal> {
        let mut state = self.0.lock().unwrap();
        loop {
            if after.is_some_and(|r| r > state.revision) {
                return Err(Refusal::Gap);
            }
            if let Some(cut) = &state.cut
                && after != Some(state.revision)
            {
                let sampled_ms = cut.end_ms;
                let revision = state.revision;
                let alerts = state.alerts.clone();
                drop(state);
                if clock()?.0.saturating_sub(sampled_ms.0) > MAX_GAP_MS {
                    return Err(Refusal::Offline);
                }
                return Ok(Outcome::PressureAlerts(Box::new(PressureAlerts {
                    instance,
                    revision,
                    sampled_ms,
                    alerts: (*alerts).clone(),
                })));
            }
            let wake = state.changed.listen()?;
            drop(state);
            channel
                .wait_for_change(&wake)
                .map_err(|_| Refusal::Offline)?;
            state = self.0.lock().unwrap();
        }
    }

    pub fn report(&self, instance: Instance, job: Option<&Job>) -> Result<PressureReport, Refusal> {
        let cut = self.0.lock().unwrap().cut.clone().ok_or(Refusal::Busy)?;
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
                    if let Some(active) = cut.cache_pressure() {
                        crate::viewport::set_pressure(active);
                    }
                    keeper.pressure.publish(cut);
                }
                drop(keeper);
                thread::sleep(PERIOD);
            }
        })?;
    Ok(())
}
