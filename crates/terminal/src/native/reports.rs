use super::{Replies, c_void, slice};
use gentrix_protocol::{
    ProgramReport, REPORT_LIMIT, ReportChange, ReportStep, ReportedNeed, ReportedState, Revision,
};
use std::{collections::VecDeque, time::Instant};

#[repr(C)]
struct Text {
    ptr: *const u8,
    len: usize,
}

impl Text {
    unsafe fn read(&self) -> &str {
        if self.len == 0 {
            return "";
        }
        // SAFETY: the OSC callback lends a validated UTF-8 string for the
        // duration of this call only. Empty strings need not have a pointer.
        unsafe { std::str::from_utf8_unchecked(slice::from_raw_parts(self.ptr, self.len)) }
    }
}

struct Record {
    updated: Instant,
    id: String,
    state: ReportedState,
    kind: Option<ReportedNeed>,
    progress: Option<u8>,
    app: String,
    title: String,
    message: String,
}

fn transient(state: ReportedState) -> bool {
    !matches!(state, ReportedState::Done | ReportedState::Error)
}

struct Observation {
    at: Instant,
    step: ReportStep,
}

#[derive(Default)]
struct Root {
    // Only the last explicit name since release, never copied into a step.
    app: String,
    state: Option<ReportedState>,
    turn: Option<Revision>,
    sequence: Revision,
    steps: VecDeque<Observation>,
    evicted: bool,
}

impl Root {
    fn observe(&mut self, record: &Record) {
        if !record.app.is_empty() && self.app != record.app {
            if !self.app.is_empty() {
                self.state = None;
                self.push(record.updated, ReportChange::AppChanged, None, None);
            }
            self.app.clone_from(&record.app);
        }
        // Current records still refresh on repeats, but keep the time, kind
        // and progress at which we first observed this state.
        if self.state.replace(record.state) == Some(record.state) {
            return;
        }
        let change = match record.state {
            ReportedState::Idle => ReportChange::Idle,
            ReportedState::Working => ReportChange::Working,
            ReportedState::Blocked => ReportChange::Blocked,
            ReportedState::Done => ReportChange::Done,
            ReportedState::Error => ReportChange::Error,
        };
        self.push(record.updated, change, record.kind, record.progress);
    }

    fn release(&mut self, change: ReportChange) {
        // Helper-only traffic and repeated boundaries are not observations.
        if self.state.take().is_some() {
            self.app.clear();
            self.push(Instant::now(), change, None, None);
        }
    }

    fn push(
        &mut self,
        at: Instant,
        change: ReportChange,
        kind: Option<ReportedNeed>,
        progress: Option<u8>,
    ) {
        let Ok(sequence) = self.sequence.next() else {
            self.evicted = true;
            return;
        };
        self.sequence = sequence;
        // A turn is just the opening observation's sequence. Idle preserves
        // it; a result or boundary carries it once and then closes it.
        let turn = match change {
            ReportChange::Working | ReportChange::Blocked => {
                Some(*self.turn.get_or_insert(sequence))
            }
            ReportChange::Idle => self.turn,
            _ => self.turn.take(),
        };
        if self.steps.len() == REPORT_LIMIT {
            self.steps.pop_front();
            self.evicted = true;
        }
        self.steps.push_back(Observation {
            at,
            step: ReportStep {
                sequence,
                turn,
                change,
                kind,
                progress,
                age_ms: 0,
            },
        });
    }

    fn timeline(&self) -> (Vec<ReportStep>, bool) {
        let now = Instant::now();
        let steps = self
            .steps
            .iter()
            .rev()
            .map(|s| ReportStep {
                age_ms: now.duration_since(s.at).as_millis() as u64,
                ..s.step
            })
            .collect();
        (steps, self.evicted)
    }
}

// Oldest first. The cap bounds even a complete subtree operation. No heap
// storage or extra parsing for programs that don't send reports.
#[derive(Default)]
pub(super) struct Reports {
    records: Vec<Record>,
    transients: usize,
    evicted: bool,
    ended: bool,
    root: Root,
    pub(super) prompts: u64,
}

impl Reports {
    pub(super) fn inherit_lifetime(&mut self, previous: &Self) {
        self.ended = previous.ended;
        self.root.sequence = previous.root.sequence;
        self.root.evicted = self.root.sequence.0 != 0;
    }

    pub(super) fn timeline(&self) -> (Vec<ReportStep>, bool) {
        self.root.timeline()
    }

    pub(super) fn evidence(&self) -> gentrix_protocol::RootEvidence {
        let mut sample = gentrix_protocol::RootEvidence {
            root: self.root.state,
            last_change: self.root.steps.back().map(|s| s.step.change),
            working_helpers: 0,
            blocked_helpers: 0,
            evicted: self.evicted || self.root.evicted,
        };
        for record in &self.records {
            if !record.id.is_empty() {
                match record.state {
                    ReportedState::Working => sample.working_helpers += 1,
                    ReportedState::Blocked => sample.blocked_helpers += 1,
                    _ => (),
                }
            }
        }
        sample
    }

    pub(super) fn has_transients(&self) -> bool {
        // Helper traffic can displace the root from the current table
        // without closing its episode in the independent timeline.
        self.transients != 0 || self.root.state.is_some_and(transient)
    }

    fn clear(&mut self, id: &str) {
        if id.is_empty() {
            self.root.release(ReportChange::Clear);
            self.records.clear();
            self.transients = 0;
            self.evicted = false;
        } else {
            self.records.retain(|r| {
                let remove =
                    r.id.strip_prefix(id)
                        .is_some_and(|s| s.is_empty() || s.starts_with('/'));
                if remove && transient(r.state) {
                    self.transients -= 1;
                }
                !remove
            });
        }
    }

    pub(super) fn release(&mut self, change: ReportChange) {
        self.root.release(change);
        if self.has_transients() {
            self.records.retain(|r| !transient(r.state));
            self.transients = 0;
        }
    }

    pub(super) fn end(&mut self) {
        if !self.ended {
            self.release(ReportChange::Ended);
            self.ended = true;
        }
    }

    fn remove(&mut self, index: usize) {
        self.transients -= usize::from(transient(self.records.remove(index).state));
    }

    fn update(&mut self, record: Record) {
        if record.id.is_empty() {
            self.root.observe(&record);
        }
        if let Some(index) = self.records.iter().rposition(|r| r.id == record.id) {
            self.remove(index);
        } else if self.records.len() == REPORT_LIMIT {
            self.evicted = true;
            self.remove(0);
        }
        self.transients += usize::from(transient(record.state));
        self.records.push(record);
    }

    fn app<'a>(&'a self, record: &'a Record) -> Option<&'a Record> {
        if !record.app.is_empty() {
            return Some(record);
        }
        let mut path = record.id.as_str();
        while !path.is_empty() {
            path = path.rsplit_once('/').map_or("", |(parent, _)| parent);
            if let Some(parent) = self
                .records
                .iter()
                .find(|r| r.id == path && !r.app.is_empty())
            {
                return Some(parent);
            }
        }
        None
    }

    pub(super) fn blocked(&self) -> (usize, Option<u64>, bool) {
        let mut blocked = self
            .records
            .iter()
            .rev()
            .filter(|r| r.state == ReportedState::Blocked);
        let newest = blocked
            .next()
            .map(|r| r.updated.elapsed().as_millis() as u64);
        let count = usize::from(newest.is_some()) + blocked.count();
        (count, newest, self.evicted)
    }

    pub(super) fn snapshot(&self) -> (Vec<ProgramReport>, bool) {
        let now = Instant::now();
        let records = self
            .records
            .iter()
            .rev()
            .map(|r| {
                // Resolve on read: a later update can replace or remove the
                // nearest ancestor's app without changing the child's age.
                let source = self.app(r);
                ProgramReport {
                    id: r.id.clone(),
                    state: r.state,
                    kind: r.kind,
                    progress: r.progress,
                    app: source.map(|s| s.app.clone()),
                    inherited_from: source.filter(|s| s.id != r.id).map(|s| s.id.clone()),
                    title: r.title.clone(),
                    message: r.message.clone(),
                    age_ms: now.duration_since(r.updated).as_millis() as u64,
                }
            })
            .collect();
        (records, self.evicted)
    }
}

// libghostty already rejects control characters and malformed reports. Make
// formatting overrides, invisible separators and line breaks visible outside
// the grid. Preserve joiners used by normal scripts and emoji.
fn display(text: &str) -> String {
    text.chars()
        .map(|ch| match ch {
            '\u{ad}'
            | '\u{61c}'
            | '\u{180e}'
            | '\u{200b}'
            | '\u{200e}'
            | '\u{200f}'
            | '\u{2028}'..='\u{202e}'
            | '\u{2060}'..='\u{206f}'
            | '\u{feff}'
            | '\u{fff9}'..='\u{fffb}'
            | '\u{e0000}'..='\u{e007f}' => '\u{fffd}',
            _ => ch,
        })
        .collect()
}

#[unsafe(no_mangle)]
unsafe extern "C" fn gentrix_vt_prompt(context: *mut c_void) {
    // SAFETY: exclusive synchronous borrow, as for gentrix_vt_marker.
    let reports = &mut unsafe { &mut *context.cast::<Replies>() }.reports;
    reports.prompts = reports.prompts.wrapping_add(1);
    reports.release(ReportChange::Prompt);
}

#[unsafe(no_mangle)]
unsafe extern "C" fn gentrix_vt_report(
    context: *mut c_void,
    state: u8,
    kind: u8,
    progress: i8,
    id: Text,
    app: Text,
    title: Text,
    message: Text,
) {
    // SAFETY: the bridge supplies the exclusive Replies context and four
    // GhosttyStrings borrowed until this callback returns.
    let reports = &mut unsafe { &mut *context.cast::<Replies>() }.reports;
    let id = unsafe { id.read() };
    let state = match state {
        0 => ReportedState::Idle,
        1 => ReportedState::Working,
        2 => ReportedState::Done,
        3 => ReportedState::Blocked,
        4 => ReportedState::Error,
        5 => return reports.clear(id),
        _ => return,
    };
    let kind = match kind {
        1 => Some(ReportedNeed::Permission),
        2 => Some(ReportedNeed::Question),
        3 => Some(ReportedNeed::Auth),
        _ => None,
    };
    // Ignore late transients before replacing anything: a final result for
    // the same ID may already have arrived while the PTY was draining.
    if reports.ended && transient(state) {
        return;
    }
    // SAFETY: consume the remaining callback strings before returning.
    let (app, title, message) = unsafe { (app.read(), title.read(), message.read()) };
    reports.update(Record {
        updated: Instant::now(),
        id: id.into(),
        state,
        kind,
        progress: progress.try_into().ok(),
        app: app.into(),
        title: display(title),
        message: display(message),
    });
}
