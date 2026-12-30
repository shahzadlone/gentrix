//! Positive observations only. A disconnected subscription, missing PID or
//! stop receipt is never an exit. A fresh cut recovers a compacted interval.
use super::*;
use std::collections::HashMap;

#[derive(Default)]
pub(super) struct Ledger {
    // A program can finish before its launch receipt reaches the writer.
    // Only the exact published opening may make a buffered fact durable.
    live: HashMap<RunId, Entry>,
    prior: HashMap<RunId, RunObservation>,
}

#[derive(Default)]
struct Entry {
    opening: Option<(Target, OperationId)>,
    observed: Option<RunObservation>,
}

impl Ledger {
    pub fn restore(
        &mut self,
        target: Target,
        operation: OperationId,
        fact: Option<RunObservation>,
        current: Instance,
    ) -> io::Result<()> {
        if target.instance == current {
            if self
                .live
                .insert(
                    target.run,
                    Entry {
                        opening: Some((target, operation)),
                        observed: fact,
                    },
                )
                .is_some()
            {
                return Err(io::ErrorKind::InvalidData.into());
            }
        } else if let Some(fact) = fact {
            self.prior.insert(target.run, fact);
        }
        Ok(())
    }

    pub fn opened(
        &mut self,
        db: &mut Catalog,
        target: Target,
        operation: OperationId,
    ) -> io::Result<()> {
        let entry = self.live.entry(target.run).or_default();
        if entry.opening.is_some_and(|old| old != (target, operation)) {
            return Err(io::ErrorKind::InvalidData.into());
        }
        if entry.opening.is_none() {
            entry.opening = Some((target, operation));
            if let Some(fact) = entry.observed {
                db.observe(operation, fact)?;
            }
        }
        Ok(())
    }

    pub fn record(&mut self, db: &mut Catalog, mut fact: RunObservation) -> io::Result<()> {
        let entry = self.live.entry(fact.target.run).or_default();
        if let Some(old) = entry.observed {
            fact = old.merge(fact).ok_or(io::ErrorKind::InvalidData)?;
            if old == fact {
                return Ok(());
            }
        }
        if let Some((target, operation)) = entry.opening {
            if target != fact.target {
                return Err(io::ErrorKind::InvalidData.into());
            }
            db.observe(operation, fact)?;
        }
        entry.observed = Some(fact);
        Ok(())
    }

    pub fn previous(&self, target: Target) -> Option<RunObservation> {
        self.prior
            .get(&target.run)
            .filter(|f| f.target == target)
            .copied()
    }
}

fn fact(program: Program) -> Option<RunObservation> {
    if program.exit.is_none() && program.owner_loss.is_none() {
        return None;
    }
    Some(RunObservation {
        target: program.target,
        code: program.exit,
        drained: program.eof,
        workload_oom: program.workload_oom,
        owner_loss: program.owner_loss,
    })
}

pub(super) fn follow(mut peer: Peer, queue: mpsc::SyncSender<Work>) -> io::Result<()> {
    let mut cursor = None;
    loop {
        let action = match cursor {
            None => Action::Observe { tab: None },
            Some(after) => Action::FollowEvents { after },
        };
        let send = |program| -> io::Result<()> {
            if let Some(observed) = fact(program) {
                queue
                    .send(Work::Observed(observed))
                    .map_err(|_| io::ErrorKind::BrokenPipe)?;
            }
            Ok(())
        };
        match peer.call(action, &[])? {
            Outcome::Observation(cut)
                if cursor.is_none() && cut.layout.instance == peer.instance =>
            {
                for program in cut.programs {
                    send(program)?;
                }
                cursor = Some(cut.cursor);
            }
            Outcome::Events {
                cursor: next,
                events,
            } if cursor.is_some_and(|prior| {
                next.keeper == prior.keeper && next.sequence > prior.sequence
            }) =>
            {
                for event in events {
                    if let Activity::Program(program) | Activity::Opened { program, .. } =
                        event.activity
                    {
                        send(program)?;
                    }
                }
                cursor = Some(next);
            }
            Outcome::Refused(Refusal::Gap) if cursor.is_some() => cursor = None,
            _ => return Err(io::ErrorKind::InvalidData.into()),
        }
    }
}
