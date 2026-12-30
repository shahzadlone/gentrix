//! A review exists only on the connection that requested it. No implicit
//! process-group expansion, forced kill, or promotion of a signal to an exit.
use super::*;
use std::os::unix::fs::MetadataExt;

#[derive(Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Evidence {
    pub(super) member: Member,
    file: Option<(u64, u64)>,
}

pub enum Reviewed {
    Finished(i32),
    Signals(Vec<Stop>),
}

pub struct Review {
    tab: TabId,
    revision: Revision,
    change: Change,
    expires: Revision,
    members: Vec<(Evidence, Option<ReviewId>)>,
}

impl Evidence {
    pub fn observe(status: Status) -> Result<Self, Refusal> {
        if status.grants.writer.owner.is_some() || status.grants.size.owner.is_some() {
            return Err(Refusal::Conflict);
        }
        if status.exit.is_some() && status.eof {
            return Ok(Self {
                member: Member {
                    status,
                    executable: None,
                },
                file: None,
            });
        }
        let pid = status.pid;
        if status.exit.is_some()
            || status.eof
            || status.foreground != Some(pid as i32)
            || status.reply_gap
        {
            return Err(Refusal::Denied);
        }
        // A foreground leader alone is not evidence that there are no
        // background jobs. Missing process facts always block approval.
        let path = std::path::PathBuf::from(format!("/proc/{pid}"));
        let info = fs::read_to_string(path.join("status")).map_err(|_| Refusal::Denied)?;
        let ignored = info
            .lines()
            .find_map(|s| s.strip_prefix("SigIgn:"))
            .and_then(|v| u64::from_str_radix(v.trim(), 16).ok())
            .ok_or(Refusal::Denied)?;
        if ignored & (1 << (libc::SIGTERM - 1)) != 0 {
            return Err(Refusal::Denied);
        }
        for thread in fs::read_dir(path.join("task")).map_err(|_| Refusal::Denied)? {
            let children = thread.map_err(|_| Refusal::Denied)?.path().join("children");
            if !fs::read(children).map_err(|_| Refusal::Denied)?.is_empty() {
                return Err(Refusal::Denied);
            }
        }
        let exe = path.join("exe");
        let name = fs::read_link(&exe).map_err(|_| Refusal::Denied)?;
        let file = fs::metadata(exe).map_err(|_| Refusal::Denied)?;
        let name = name.to_str().ok_or(Refusal::Denied)?;
        if name.ends_with(" (deleted)") {
            return Err(Refusal::Denied);
        }
        Ok(Self {
            member: Member {
                status,
                executable: Some(name.to_owned()),
            },
            file: Some((file.dev(), file.ino())),
        })
    }
}

impl Review {
    pub fn issue(
        tab: TabId,
        revision: Revision,
        scope: ReviewScope,
        jobs: &[Arc<Job>],
    ) -> Result<(Self, Outcome), Refusal> {
        let review = ReviewId::new(nonce().map_err(|_| Refusal::Offline)?).unwrap();
        let members: Vec<_> = jobs
            .iter()
            .map(|job| {
                let prior = job.last_emergency();
                let status = job.status()?;
                if matches!(scope, ReviewScope::Finished(_))
                    && (status.exit.is_none() || !status.eof)
                {
                    return Err(Refusal::Busy);
                }
                Ok((Evidence::observe(status)?, prior))
            })
            .collect::<Result<_, _>>()?;
        if matches!(scope, ReviewScope::Job(_)) && members[0].0.member.status.exit.is_some() {
            return Err(Refusal::Exited);
        }
        let reply = Outcome::Review {
            review,
            members: members.iter().map(|(e, _)| e.member.clone()).collect(),
        };
        let expires = Revision(desk::clock()?.0 + 60_000);
        Ok((
            Self {
                tab,
                revision,
                expires,
                change: scope.confirmed(review),
                members,
            },
            reply,
        ))
    }
    pub fn apply(
        self,
        request: Edit,
        now: Revision,
        jobs: &[Arc<Job>],
    ) -> Result<Reviewed, Refusal> {
        if self.tab != request.tab
            || self.revision != request.expected
            || self.change != request.change
            || now >= self.expires
            || self.members.len() != jobs.len()
        {
            return Err(Refusal::Stale);
        }
        // Check everyone before signalling anyone. All job gates are held and
        // the placement reserved; output/exit can still race individual sends.
        for (job, (prior, emergency)) in jobs.iter().zip(&self.members) {
            // Emergency control does not edit a tab revision. It must still
            // invalidate an earlier review, even if the handler was silent.
            if job.last_emergency() != *emergency || Evidence::observe(job.status()?)? != *prior {
                return Err(Refusal::Stale);
            }
        }
        if matches!(self.change, Change::Close { .. }) {
            // Closing is strictly a layout operation. Never enter the signal loop.
            let status = &self.members[0].0.member.status;
            return status
                .exit
                .filter(|_| status.eof)
                .map(Reviewed::Finished)
                .ok_or(Refusal::Busy);
        }
        let mut stops = Vec::with_capacity(jobs.len());
        let mut blocked = false;
        for (job, (prior, _)) in jobs.iter().zip(self.members) {
            let state = if prior.member.status.exit.is_some() {
                StopState::Exited
            } else if blocked {
                StopState::Blocked
            } else {
                job.stop(prior)
            };
            blocked |= matches!(state, StopState::Blocked | StopState::Unknown);
            stops.push(Stop {
                pane: job.target.pane,
                state,
            });
        }
        Ok(Reviewed::Signals(stops))
    }
}
