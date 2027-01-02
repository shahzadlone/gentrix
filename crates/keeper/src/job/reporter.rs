//! Separate from guest OSC records: only a peer in this terminal's current
//! foreground group may publish. Its text and session identity are still claims.
use super::*;
use gentrix_local::project::files::display_control;
use std::collections::VecDeque;

#[derive(Default)]
pub(super) struct Ledger {
    sequence: Revision,
    active: Option<Box<ActiveReporter>>,
    events: VecDeque<(Instant, ReporterEvent)>,
    evicted: bool,
}

fn text(value: &str, limit: usize) -> bool {
    value.len() <= limit && !value.chars().any(display_control)
}

fn label(value: &str, limit: usize) -> bool {
    !value.trim().is_empty() && text(value, limit)
}

impl Ledger {
    pub(super) fn claims(&self) -> (Option<ReportedState>, bool) {
        self.active.as_ref().map_or((None, false), |active| {
            (
                active.status.as_ref().map(|s| s.state),
                active.session.is_some(),
            )
        })
    }

    pub(super) fn active(&self) -> bool {
        self.active.is_some()
    }

    pub(super) fn reset(&mut self) {
        if self.sequence.0 != 0 {
            self.sequence.0 = self.sequence.0.saturating_add(1);
            self.active = None;
            self.events.clear();
            self.evicted = true;
        }
    }

    pub(super) fn observe(&mut self, foreground: Option<i32>) {
        if let (Some(active), Some(group)) = (&self.active, foreground)
            && active.group != group
        {
            self.release(ReporterRelease::Foreground);
        }
    }

    pub(super) fn release(&mut self, reason: ReporterRelease) {
        if let Some(old) = self.active.take() {
            self.append(
                old.source,
                old.group,
                ReporterChange::Release {},
                Some(reason),
            );
        }
    }

    fn append(
        &mut self,
        source: Revision,
        group: i32,
        change: ReporterChange,
        reason: Option<ReporterRelease>,
    ) {
        // A live source always reserves the last sequence for its release.
        self.sequence.0 += 1;
        if self.events.len() == REPORTER_LIMIT {
            self.events.pop_front();
            self.evicted = true;
        }
        self.events.push_back((
            Instant::now(),
            ReporterEvent {
                source,
                sequence: self.sequence,
                group,
                age_ms: 0,
                change,
                reason,
            },
        ));
    }

    fn accept(&mut self, update: ReporterUpdate, group: i32) -> Result<Outcome, Refusal> {
        if self.sequence != update.after || self.active.as_ref().map(|a| a.source) != update.source
        {
            return Err(Refusal::Stale);
        }
        let sequence = self.sequence.next()?;
        let source = update.source.unwrap_or(sequence);
        let target = update.target;
        match &update.change {
            ReporterChange::Release {} => {
                if self.active.is_none() {
                    return Err(Refusal::Stale);
                }
                self.release(ReporterRelease::Explicit);
                return Ok(Outcome::Reported {
                    target,
                    sequence: self.sequence,
                    source,
                });
            }
            ReporterChange::Status(s) => {
                if !label(&s.app, 96)
                    || !text(&s.title, 128)
                    || !text(&s.message, 512)
                    || s.progress.is_some_and(|p| p > 100)
                    || (s.kind.is_some() && s.state != ReportedState::Blocked)
                {
                    return Err(Refusal::Invalid);
                }
            }
            ReporterChange::Session(s) => {
                if !label(&s.adapter, 64) || !label(&s.session_id, 512) {
                    return Err(Refusal::Invalid);
                }
            }
        }
        sequence.next()?;
        let active = self.active.get_or_insert_with(|| {
            Box::new(ActiveReporter {
                source,
                group,
                status: None,
                session: None,
            })
        });
        match &update.change {
            ReporterChange::Status(status) => {
                if active
                    .status
                    .as_ref()
                    .is_some_and(|old| old.app != status.app)
                {
                    active.session = None;
                }
                active.status = Some(status.clone());
            }
            ReporterChange::Session(session) => {
                // Identity alone cannot report a new conversation as finished.
                if active.session.as_ref() != Some(session) {
                    active.status = None;
                    active.session = Some(session.clone());
                }
            }
            ReporterChange::Release {} => unreachable!(),
        }
        self.append(source, group, update.change, None);
        Ok(Outcome::Reported {
            target,
            sequence: self.sequence,
            source,
        })
    }
}

impl Owner {
    pub(super) fn report(&mut self, pid: u32, update: ReporterUpdate) -> Result<Outcome, Refusal> {
        if self.target != update.target {
            return Err(Refusal::Stale);
        }
        if self.eof || self.exit.is_some() {
            return Err(Refusal::Exited);
        }
        let pid = i32::try_from(pid).map_err(|_| Refusal::Invalid)?;
        // The node bound pid to the installed submitting peer. Recheck the
        // kernel session and foreground at the serialized point of application.
        // SAFETY: getsid and getpgid only query a positive process ID.
        if pid <= 0 || unsafe { libc::getsid(pid) } != self.pty.pid() as i32 {
            return Err(Refusal::Denied);
        }
        let group = self.pty.foreground().map_err(|_| Refusal::Denied)?;
        self.observe_report_group(Some(group));
        // SAFETY: pid is the positive verified peer PID above.
        if unsafe { libc::getpgid(pid) } != group {
            return Err(Refusal::Denied);
        }
        self.reporter.accept(update, group)
    }

    pub(super) fn reporter_history(&mut self) -> Outcome {
        let foreground = self.pty.foreground().ok();
        self.observe_report_group(foreground);
        let now = Instant::now();
        let ledger = &self.reporter;
        let events = ledger
            .events
            .iter()
            .rev()
            .map(|(at, e)| ReporterEvent {
                age_ms: now.duration_since(*at).as_millis() as u64,
                ..e.clone()
            })
            .collect();
        Outcome::Reporter(Box::new(ReporterHistory {
            target: self.target,
            sequence: ledger.sequence,
            foreground,
            active: ledger.active.as_deref().cloned(),
            evicted: ledger.evicted,
            events,
        }))
    }
}
