//! One suspend-aware alarm for all parked tabs. The journal lock orders a
//! deadline observation against publication of recovery, End or a new hold.
//! The alarm owns no desk, PTY, grants or authority to signal a process.
use super::*;
use std::{
    fs::File,
    io::Read,
    os::fd::{AsRawFd, FromRawFd},
    thread,
};

struct Pending {
    tab: TabId,
    revision: Revision,
    operation: OperationId,
    deadline: Revision,
}

#[derive(Default)]
pub(super) struct Reviews {
    pending: VecDeque<Pending>,
    timer: Option<File>,
}

impl Reviews {
    fn first(&self) -> Option<Revision> {
        self.pending.front().map(|p| p.deadline)
    }

    pub(super) fn change(
        &mut self,
        tab: TabId,
        operation: OperationId,
        revision: Revision,
        hold: Option<Hold>,
    ) {
        let prior = self.first();
        match hold {
            None => self.pending.retain(|p| p.tab != tab),
            Some(hold) if hold.operation != operation => {
                // A partial End fences an old review but never rearms a due hold.
                if let Some(p) = self.pending.iter_mut().find(|p| p.tab == tab) {
                    p.revision = revision;
                }
            }
            Some(hold) => {
                let Some(deadline) = hold.deadline_ms else {
                    return;
                };
                // Keep acceptance order among equal deadlines, including groups.
                let index = self.pending.partition_point(|p| p.deadline <= deadline);
                self.pending.insert(
                    index,
                    Pending {
                        tab,
                        revision,
                        operation,
                        deadline,
                    },
                );
            }
        }
        if self.first() != prior {
            self.arm();
        }
    }

    fn arm(&self) {
        let Some(timer) = &self.timer else { return };
        // Absolute CLOCK_BOOTTIME milliseconds, as recorded on acceptance.
        // A zero value disarms the timer after the final recovery or review.
        let next = self.first().unwrap_or_default().0;
        let spec = libc::itimerspec {
            it_interval: libc::timespec {
                tv_sec: 0,
                tv_nsec: 0,
            },
            it_value: libc::timespec {
                tv_sec: (next / 1000) as _,
                tv_nsec: ((next % 1000) * 1_000_000) as _,
            },
        };
        // SAFETY: the timer stays open and spec is initialized for this call.
        let result = unsafe {
            libc::timerfd_settime(
                timer.as_raw_fd(),
                libc::TFD_TIMER_ABSTIME,
                &spec,
                std::ptr::null_mut(),
            )
        };
        if result < 0 {
            eprintln!(
                "Park review alarm unavailable: {}. Check gentrix parked.",
                io::Error::last_os_error()
            );
        }
    }
}

impl Journal {
    fn due(&mut self, now: Revision) -> bool {
        let mut reported = false;
        while self.reviews.first().is_some_and(|deadline| deadline <= now) {
            let p = self.reviews.pending.pop_front().unwrap();
            self.append(
                Some(p.tab),
                Activity::ReviewDue {
                    operation: p.operation,
                    revision: p.revision,
                    deadline_ms: p.deadline,
                    observed_ms: now,
                },
            );
            reported = true;
        }
        if reported {
            self.reviews.arm();
        }
        reported
    }
}

impl Feed {
    pub(crate) fn start_reviews(self: &Arc<Self>) -> io::Result<()> {
        // SAFETY: timerfd_create takes scalar arguments and returns an owned fd.
        let fd = unsafe { libc::timerfd_create(libc::CLOCK_BOOTTIME, libc::TFD_CLOEXEC) };
        if fd < 0 {
            return Err(io::Error::last_os_error());
        }
        // SAFETY: File takes ownership of the new descriptor exactly once.
        let mut timer = unsafe { File::from_raw_fd(fd) };
        self.journal.lock().unwrap().reviews.timer = Some(timer.try_clone()?);
        let feed = Arc::clone(self);
        thread::Builder::new()
            .name("park-review".into())
            .spawn(move || {
                while timer.read_exact(&mut [0; 8]).is_ok() {
                    // A wake may belong to an already recovered tab. Recheck the
                    // current queue under the same lock as hold publication.
                    let mut journal = feed.journal.lock().unwrap();
                    let Ok(now) = desk::clock() else {
                        break;
                    };
                    if journal.due(now) {
                        drop(journal);
                        feed.changed.notify_all();
                    }
                }
                eprintln!("Park review alarm stopped. Check gentrix parked.");
            })?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn threshold_and_partial_end_do_not_rearm_or_duplicate_review() {
        let mut journal = Journal::default();
        let tab = TabId::new(1).unwrap();
        let op = |n| OperationId::new(n).unwrap();
        let hold = Hold {
            operation: op(1),
            accepted_ms: Revision(23),
            seconds: Some(600),
            deadline_ms: Some(Revision(600_023)),
        };
        let change = |operation, revision| Activity::Changed {
            operation,
            revision: Revision(revision),
            hold: Some(hold),
            ended: false,
        };
        journal.append(Some(tab), change(op(1), 2));
        assert!(!journal.due(Revision(599_023)));
        journal.append(Some(tab), change(op(2), 3));
        assert!(!journal.due(Revision(600_022)));
        assert!(journal.due(Revision(600_023)));
        assert_eq!(
            journal.history.back().unwrap().activity,
            Activity::ReviewDue {
                operation: op(1),
                revision: Revision(3),
                deadline_ms: Revision(600_023),
                observed_ms: Revision(600_023),
            }
        );
        journal.append(Some(tab), change(op(3), 4));
        assert!(!journal.due(Revision(601_023)));
        assert_eq!(journal.sequence, Revision(4));
    }
}
