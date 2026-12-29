//! Last-resort, person-reviewed SIGTERM. No dependency on the catalog, its
//! operation slots or the durable keeper witness. Never edit the saved layout.
use super::*;

pub(super) struct Challenge {
    scope: EmergencyTarget,
    review: ReviewId,
    expires: Revision,
    prior: Option<ReviewId>,
    evidence: end::Evidence,
}

impl State {
    fn emergency_job(&self, scope: EmergencyTarget) -> Result<&Arc<Job>, Refusal> {
        let target = scope.target;
        if target.instance != self.layout.instance {
            return Err(Refusal::Stale);
        }
        let Some(version) = scope.tab else {
            return self
                .temporary
                .job(target.pane)
                .filter(|job| scope.hold.is_none() && job.target == target)
                .ok_or(Refusal::Stale);
        };
        let tab = self
            .layout
            .tabs
            .iter()
            .find(|t| t.id == version.tab)
            .ok_or(Refusal::Missing)?;
        if tab.revision != version.revision
            || tab.end.is_some()
            || tab.hold.map(|h| h.operation) != scope.hold
            || !tab.targets().any(|t| t == target)
        {
            return Err(Refusal::Stale);
        }
        if self.pending.contains(&tab.id) {
            return Err(Refusal::Busy);
        }
        Ok(&self.jobs[&target.pane])
    }
}

impl Keeper {
    pub(super) fn review_emergency(
        &self,
        scope: EmergencyTarget,
    ) -> Result<(Challenge, Outcome), Refusal> {
        let job = self.state.lock().unwrap().emergency_job(scope)?.clone();
        let _gate = job.parked.try_read().map_err(|_| Refusal::Busy)?;
        job.check_park()?;
        let status = job.status()?;
        if status.exit.is_some() {
            return Err(Refusal::Exited);
        }
        let evidence = end::Evidence::observe(status)?;
        let review = ReviewId::new(nonce().map_err(|_| Refusal::Offline)?).unwrap();
        let preview = Outcome::Review {
            review,
            members: vec![evidence.member.clone()],
        };
        Ok((
            Challenge {
                scope,
                review,
                expires: Revision(desk::clock()?.0 + 60_000),
                prior: job.last_emergency(),
                evidence,
            },
            preview,
        ))
    }

    pub(super) fn emergency_stop(
        &self,
        challenge: Challenge,
        review: ReviewId,
    ) -> Result<Outcome, Refusal> {
        if challenge.review != review || desk::clock()? >= challenge.expires {
            return Err(Refusal::Stale);
        }
        let scope = challenge.scope;
        let job = self.job(scope.target)?;
        // Single gate only. No desk lock spans a PTY round trip. A concurrent
        // move, park, recovery or durable review either wins or sees pending.
        let _gate = job.parked.try_write().map_err(|_| Refusal::Busy)?;
        if job.last_emergency() != challenge.prior {
            return Err(Refusal::Stale);
        }
        job.check_park()?;
        if end::Evidence::observe(job.status()?)? != challenge.evidence {
            return Err(Refusal::Stale);
        }
        {
            let mut state = self.state.lock().unwrap();
            state.emergency_job(scope)?;
            if desk::clock()? >= challenge.expires {
                return Err(Refusal::Stale);
            }
            if let Some(version) = scope.tab {
                state.pending.insert(version.tab);
            }
        }
        // Even Unknown consumes this review and invalidates older reviews.
        // The owner checks the same facts again before using its pidfd.
        let state = job.stop(challenge.evidence);
        let receipt = EmergencyReceipt {
            scope,
            review,
            state,
            durable: false,
        };
        *job.emergency.lock().unwrap() = Some(receipt);
        if let Some(version) = scope.tab {
            let mut desk = self.state.lock().unwrap();
            self.feed.publish(
                version.tab,
                Activity::Emergency {
                    review,
                    stop: Stop {
                        pane: scope.target.pane,
                        state,
                    },
                },
            );
            desk.pending.remove(&version.tab);
        }
        Ok(Outcome::Emergency(receipt))
    }

    pub(super) fn inspect_emergency(
        &self,
        keeper: KeeperId,
        pane: PaneId,
        review: ReviewId,
    ) -> Result<Outcome, Refusal> {
        if self.instance.keeper != keeper {
            return Err(Refusal::Stale);
        }
        let state = self.state.lock().unwrap();
        let job = state
            .jobs
            .get(&pane)
            .or_else(|| state.temporary.job(pane))
            .ok_or(Refusal::Missing)?;
        let receipt = *job.emergency.lock().unwrap();
        receipt
            .filter(|r| r.review == review)
            .map(Outcome::Emergency)
            .ok_or(Refusal::Missing)
    }
}
