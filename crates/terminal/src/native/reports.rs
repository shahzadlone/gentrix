use super::{Replies, c_void, slice};
use gentrix_protocol::{ProgramReport, REPORT_LIMIT, ReportedNeed, ReportedState};
use std::time::Instant;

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

// Oldest first. The cap bounds even a complete subtree operation. No heap
// storage or extra parsing for programs that don't send reports.
#[derive(Default)]
pub(super) struct Reports {
    records: Vec<Record>,
    evicted: bool,
    ended: bool,
}

impl Reports {
    fn clear(&mut self, id: &str) {
        if id.is_empty() {
            self.records.clear();
            self.evicted = false;
        } else {
            self.records.retain(|r| {
                !r.id
                    .strip_prefix(id)
                    .is_some_and(|s| s.is_empty() || s.starts_with('/'))
            });
        }
    }

    fn prompt(&mut self) {
        self.records
            .retain(|r| matches!(r.state, ReportedState::Done | ReportedState::Error));
    }

    pub(super) fn end(&mut self) {
        self.prompt();
        self.ended = true;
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
    unsafe { &mut *context.cast::<Replies>() }.reports.prompt();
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
    let records = &mut reports.records;
    if let Some(index) = records.iter().rposition(|r| r.id == id) {
        records.remove(index);
    }
    // The pidfd may become readable before the final PTY fragment. Keep
    // final results but never resurrect a transient state after leader exit.
    if reports.ended && !matches!(state, ReportedState::Done | ReportedState::Error) {
        return;
    }
    if records.len() == REPORT_LIMIT {
        reports.evicted = true;
        records.remove(0);
    }
    // SAFETY: consume the remaining callback strings before returning.
    let (app, title, message) = unsafe { (app.read(), title.read(), message.read()) };
    records.push(Record {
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
