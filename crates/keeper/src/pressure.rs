//! One sampler per keeper. Read-side clients only project an immutable cut;
//! neither a busy viewer nor an absent desktop drives the sampling clock.
mod builds;
mod detector;
#[cfg(test)]
mod tests;

use crate::{Keeper, desk::clock, job::Job};
use detector::{Detector, MAX_GAP_MS};
use gentrix_local::memory::{GroupId, Levels, MAX_GROUPS, Scan};
use gentrix_protocol::*;
use std::{
    collections::{BTreeMap, BTreeSet},
    io,
    sync::{Arc, Mutex},
    thread,
    time::{Duration, Instant},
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
    builds: BuildGate,
    active: BTreeMap<OperationId, Arc<builds::Tracked>>,
}

struct Cut {
    start_ms: Revision,
    end_ms: Revision,
    host: PressureZone,
    keeper: Option<Levels>,
    leaders: BTreeMap<RunId, Levels>,
    builds: Vec<(BuildOrigin, Option<Levels>)>,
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
            let builds = self
                .builds
                .iter()
                .filter_map(|(origin, levels)| levels.as_ref()?.contains(&id).then_some(*origin))
                .collect();
            // No verified members means this is an earlier, unresolved
            // warning. Keep the identity but never an old actionable run.
            alerts.push(alert(
                episode,
                Some(AlertGroup {
                    device: id.0,
                    inode: id.1,
                    keeper,
                    runs,
                    builds,
                }),
            ));
        }
        alerts
    }
}

impl Published {
    fn remaining(&self, now: Revision) -> Result<Duration, Refusal> {
        let Some(cut) = &self.cut else {
            return Ok(Duration::from_millis(MAX_GAP_MS));
        };
        let age = now.0.saturating_sub(cut.start_ms.0);
        if age > MAX_GAP_MS {
            return Err(Refusal::Offline);
        }
        Ok(Duration::from_millis(MAX_GAP_MS + 1 - age))
    }
}

impl Monitor {
    pub fn build_gate(&self, change: Option<BuildChange>) -> Result<BuildGate, Refusal> {
        let mut state = self.0.lock().unwrap();
        if let Some(change) = change {
            if change.expected != state.builds.revision {
                return Err(Refusal::Conflict);
            }
            if state.builds.deferred != change.deferred {
                let revision = state.revision.next()?;
                state.builds = BuildGate {
                    revision: state.builds.revision.next()?,
                    deferred: change.deferred,
                };
                state.revision = revision;
                state.changed.notify();
            }
        }
        Ok(state.builds)
    }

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
            let remaining = state.remaining(clock()?)?;
            if let Some(cut) = &state.cut
                && after != Some(state.revision)
            {
                let sampled_ms = cut.end_ms;
                let revision = state.revision;
                let alerts = state.alerts.clone();
                let builds = Some(state.builds);
                drop(state);
                return Ok(Outcome::PressureAlerts(Box::new(PressureAlerts {
                    instance,
                    revision,
                    sampled_ms,
                    alerts: (*alerts).clone(),
                    builds,
                })));
            }
            let wake = state.changed.listen()?;
            drop(state);
            // Quiet samples do not wake subscribers. Recheck freshness
            // locally at expiry even if the sampler is stuck or has failed.
            let waited = channel.wait_for_reader(&*wake, Instant::now() + remaining);
            state = self.0.lock().unwrap();
            if let Err(e) = waited
                && (e.kind() != io::ErrorKind::TimedOut || state.cut.is_none())
            {
                return Err(Refusal::Offline);
            }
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
        let zones = |ids: &Levels| {
            ids.iter()
                .map(|id| GroupPressure {
                    device: id.0,
                    inode: id.1,
                    zone: cut.groups[id].clone(),
                })
                .collect()
        };
        let builds = cut
            .builds
            .iter()
            .filter(|(origin, _)| job.is_none_or(|job| job.target.run == origin.run))
            .map(|(origin, levels)| BuildPressure {
                origin: *origin,
                groups: levels.as_ref().map(zones),
            })
            .collect();
        Ok(PressureReport {
            instance,
            target: job.map(|job| job.target),
            start_ms: cut.start_ms,
            end_ms: cut.end_ms,
            stale: clock()?.0.saturating_sub(cut.start_ms.0) > MAX_GAP_MS,
            host: cut.host.clone(),
            groups: levels.map(zones),
            builds: Some(builds),
        })
    }
}

#[derive(Default)]
struct Sampler {
    host: Detector,
    groups: BTreeMap<GroupId, Detector>,
    last_keeper: Option<Levels>,
    last_leaders: BTreeMap<RunId, Levels>,
    last_builds: BTreeMap<OperationId, Levels>,
}

impl Sampler {
    fn classify(
        &mut self,
        now: u64,
        samples: BTreeMap<GroupId, MemoryGroup>,
        keeper: Option<&Levels>,
        leaders: &BTreeMap<RunId, Levels>,
        unplaced: &BTreeSet<RunId>,
        builds: &[(BuildOrigin, Option<Levels>)],
    ) -> BTreeMap<GroupId, PressureZone> {
        // A read can populate the scan before membership verification fails.
        // Admit only levels positively associated with a current subject.
        let mut groups = BTreeMap::new();
        let linked = builds.iter().filter_map(|(_, levels)| levels.as_ref());
        for levels in keeper.into_iter().chain(leaders.values()).chain(linked) {
            for &id in levels.iter() {
                groups
                    .entry(id)
                    .or_insert_with(|| self.groups.entry(id).or_default().group(now, samples[&id]));
            }
        }
        let mut uncertain = BTreeSet::new();
        if let Some(levels) = keeper {
            self.last_keeper = Some(levels.clone());
        } else if let Some(levels) = &self.last_keeper {
            uncertain.extend(levels.iter().copied());
        }
        self.last_leaders.retain(|run, levels| {
            if unplaced.contains(run) {
                uncertain.extend(levels.iter().copied());
                true
            } else {
                leaders.contains_key(run)
            }
        });
        for (&run, levels) in leaders {
            self.last_leaders.insert(run, levels.clone());
        }
        self.last_builds
            .retain(|id, _| builds.iter().any(|(origin, _)| origin.build == *id));
        for (origin, levels) in builds {
            if let Some(levels) = levels {
                self.last_builds.insert(origin.build, levels.clone());
            } else if let Some(prior) = self.last_builds.get(&origin.build) {
                uncertain.extend(prior.iter().copied());
            }
        }
        // Bound unresolved episodes independently from this pass's samples.
        let mut missing = 0;
        self.groups.retain(|id, detector| {
            if groups.contains_key(id) {
                return true;
            }
            if missing < MAX_GROUPS
                && uncertain.contains(id)
                && let Some(zone) = detector.missing(now)
            {
                groups.insert(*id, zone);
                missing += 1;
                return true;
            }
            false
        });
        groups
    }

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
        let mut unplaced = BTreeSet::new();
        for job in jobs {
            let Some(pid) = job.live_pid() else { continue };
            let levels = scan.levels(pid);
            if job.live_pid() != Some(pid) {
                continue;
            }
            if let Some(levels) = levels {
                leaders.insert(job.target.run, levels);
            } else {
                unplaced.insert(job.target.run);
            }
        }
        let builds = keeper.pressure.build_levels(None, &mut scan);
        let end_ms = clock()?;
        let groups = self.classify(
            end_ms.0,
            scan.groups,
            owner.as_ref(),
            &leaders,
            &unplaced,
            &builds,
        );
        Ok(Cut {
            start_ms,
            end_ms,
            host: self.host.host(start_ms.0, host),
            keeper: owner,
            leaders,
            builds,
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
